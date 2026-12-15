import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from threading import Event as ThreadEvent
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
import app.main as main_module
from app.scheduler import TaskSpec
from app.validation import MAX_FILE_BYTES

SAMPLE = Path(__file__).resolve().parents[1] / "sample_data" / "sales.csv"


def quick_workflow(rows):
    async def root(inputs):
        return {"simulated": True}

    async def writer(inputs):
        return {"simulated": True, "received_from": list(inputs)}

    return (
        TaskSpec("analyst", (), root),
        TaskSpec("visualizer", (), root),
        TaskSpec("writer", ("analyst", "visualizer"), writer),
    )


@pytest.fixture
def client(tmp_path):
    application = create_app(log_root=tmp_path / "runs", workflow_factory=quick_workflow)
    with TestClient(application) as test_client:
        yield test_client


def upload(client, filename="sales.csv", content=None):
    return client.post("/runs", files={"file": (filename, SAMPLE.read_bytes() if content is None else content, "text/csv")})


def settle(client, run_id):
    async def wait():
        await client.app.state.run_manager.records[run_id].background

    client.portal.call(wait)


def test_upload_starts_a_simulated_run_and_provides_status_and_jsonl_logs(client):
    response = upload(client)
    assert response.status_code == 202
    accepted = response.json()
    run_id = accepted["run_id"]
    assert str(UUID(run_id)) == run_id
    assert accepted["status"] == "pending"
    assert accepted["row_count"] == 10
    assert accepted["simulated"] is True
    assert "execution_started" not in accepted
    settle(client, run_id)
    status = client.get(accepted["status_url"]).json()
    assert status["status"] == "completed"
    assert status["simulated"] is True
    assert set(status["agents"]) == {"analyst", "visualizer", "writer"}
    assert all(agent["status"] == "completed" for agent in status["agents"].values())
    assert status["agents"]["writer"]["output"]["received_from"] == ["analyst", "visualizer"]
    events = client.get(accepted["logs_url"]).json()["events"]
    assert events[0]["event"] == "run_state" and events[0]["status"] == "pending"
    assert events[-1]["event"] == "run_state" and events[-1]["status"] == "completed"
    assert all(event["run_id"] == run_id and event["timestamp"].endswith("+00:00") for event in events)
    log_root = client.app.state.run_manager.log_root
    disk_events = [json.loads(line) for line in (log_root / run_id / "logs.jsonl").read_text().splitlines()]
    assert disk_events == events
    assert "Laptop" not in json.dumps(events)


def test_docs_and_openapi_describe_the_new_upload_contract(client):
    assert client.get("/docs").status_code == 200
    schema = client.get("/openapi.json").json()
    assert set(schema["paths"]) == {"/runs", "/runs/{run_id}", "/runs/{run_id}/logs"}
    operation = schema["paths"]["/runs"]["post"]
    assert "multipart/form-data" in operation["requestBody"]["content"]
    assert "202" in operation["responses"]
    properties = schema["components"]["schemas"]["AcceptedRun"]["properties"]
    assert "run_id" in properties and "simulated" in properties
    assert "execution_started" not in properties


def test_missing_and_invalid_uploads_do_not_create_runs_or_files(client):
    assert client.post("/runs").status_code == 422
    response = upload(client, content=b"date,product,region,revenue,units_sold\n2026-02-30,Laptop,West,1,1\n")
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["field"] == "date" and detail["row"] == 2
    assert "YYYY-MM-DD" in detail["message"]
    manager = client.app.state.run_manager
    assert manager.records == {} and manager.active_run_id is None
    assert not manager.log_root.exists()
    accepted = upload(client)
    assert accepted.status_code == 202
    settle(client, accepted.json()["run_id"])


def test_oversized_upload_returns_413_without_reserving_a_run(client):
    response = upload(client, content=b"x" * (MAX_FILE_BYTES + 1))
    assert response.status_code == 413
    assert "5 MiB" in response.json()["detail"]["message"]
    assert client.app.state.run_manager.records == {}
    assert not client.app.state.run_manager.log_root.exists()


def test_filename_does_not_control_storage_and_csv_is_not_persisted(client, monkeypatch, tmp_path):
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir()
    monkeypatch.chdir(unrelated)
    response = upload(client, filename="../../unexpected.csv")
    assert response.status_code == 202
    run_id = response.json()["run_id"]
    settle(client, run_id)
    assert list(unrelated.iterdir()) == []
    stored = list(client.app.state.run_manager.log_root.rglob("*"))
    assert {path.name for path in stored} == {run_id, "logs.jsonl"}


@pytest.mark.parametrize("path", ["/runs/unknown", "/runs/unknown/logs", "/runs/../unknown/logs", "/runs/unknown/download"])
def test_unknown_runs_and_unimplemented_download_return_404(client, path):
    assert client.get(path).status_code == 404


def test_concurrent_admission_is_atomic_polling_works_and_capacity_is_released(tmp_path):
    controls = {}

    def workflow(rows):
        controls["started"] = asyncio.Event()
        controls["release"] = asyncio.Event()

        async def held(inputs):
            controls["started"].set()
            await controls["release"].wait()
            return {"simulated": True}

        return (TaskSpec("held", (), held),)

    application = create_app(log_root=tmp_path / "runs", workflow_factory=workflow)
    with TestClient(application) as client:
        barrier = Barrier(2)

        def submit():
            barrier.wait()
            return upload(client)

        with ThreadPoolExecutor(max_workers=2) as workers:
            responses = list(workers.map(lambda _: submit(), range(2)))
        assert sorted(response.status_code for response in responses) == [202, 409]
        run_id = next(response for response in responses if response.status_code == 202).json()["run_id"]

        async def wait_started():
            await asyncio.wait_for(controls["started"].wait(), 3)

        client.portal.call(wait_started)
        assert client.get(f"/runs/{run_id}").json()["status"] == "running"
        assert client.get(f"/runs/{run_id}/logs").status_code == 200
        assert len(application.state.run_manager.records) == 1
        assert len(list((tmp_path / "runs").iterdir())) == 1
        client.portal.call(controls["release"].set)
        settle(client, run_id)
        assert client.get(f"/runs/{run_id}").json()["status"] == "completed"
        second = upload(client)
        assert second.status_code == 202
        client.portal.call(controls["release"].set)
        settle(client, second.json()["run_id"])


def test_failure_is_sanitized_descendants_skip_and_next_run_is_admitted(tmp_path):
    def broken_workflow(rows):
        async def broken(inputs):
            raise RuntimeError("SUPERSECRET_KEY raw-sales-data Laptop")

        async def writer(inputs):
            pytest.fail("The writer must be skipped")

        return (TaskSpec("broken", (), broken), TaskSpec("writer", ("broken",), writer))

    application = create_app(log_root=tmp_path, workflow_factory=broken_workflow)
    with TestClient(application) as client:
        accepted = upload(client).json()
        settle(client, accepted["run_id"])
        result = client.get(accepted["status_url"]).json()
        assert result["status"] == "failed"
        assert result["agents"]["broken"]["error_code"] == "task_failed"
        assert result["agents"]["writer"]["status"] == "skipped"
        logs = client.get(accepted["logs_url"]).text
        disk_logs = (tmp_path / accepted["run_id"] / "logs.jsonl").read_text()
        assert "SUPERSECRET" not in logs + disk_logs + json.dumps(result)
        assert "raw-sales-data" not in logs + disk_logs + json.dumps(result)
        application.state.run_manager.workflow_factory = quick_workflow
        second = upload(client)
        assert second.status_code == 202
        settle(client, second.json()["run_id"])
        assert client.get(second.json()["status_url"]).json()["status"] == "completed"


def test_initial_log_directory_failure_marks_run_failed_and_releases_capacity(tmp_path):
    blocked = tmp_path / "blocked"
    blocked.write_text("Not a directory")
    application = create_app(log_root=blocked, workflow_factory=quick_workflow)
    with TestClient(application) as client:
        accepted = upload(client).json()
        settle(client, accepted["run_id"])
        result = client.get(accepted["status_url"]).json()
        assert result["status"] == "failed" and result["error_code"] == "logging_failed"
        assert all(agent["status"] == "skipped" for agent in result["agents"].values())
        assert any(event["event"] == "log_error" for event in client.get(accepted["logs_url"]).json()["events"])
        application.state.run_manager.log_root = tmp_path / "recovered"
        second = upload(client)
        assert second.status_code == 202
        settle(client, second.json()["run_id"])
        assert client.get(second.json()["status_url"]).json()["status"] == "completed"


def test_restart_does_not_rediscover_previous_run_artifacts(tmp_path):
    with TestClient(create_app(log_root=tmp_path, workflow_factory=quick_workflow)) as first:
        accepted = upload(first).json()
        settle(first, accepted["run_id"])
    assert (tmp_path / accepted["run_id"] / "logs.jsonl").exists()
    with TestClient(create_app(log_root=tmp_path, workflow_factory=quick_workflow)) as restarted:
        assert restarted.get(accepted["status_url"]).status_code == 404
        assert restarted.get(accepted["logs_url"]).status_code == 404


def test_invalid_configured_graph_returns_safe_500_without_artifacts(tmp_path):
    def bad_workflow(rows):
        async def task(inputs):
            pytest.fail("Invalid graphs must never start")

        return (TaskSpec("a", ("missing",), task),)

    application = create_app(log_root=tmp_path / "runs", workflow_factory=bad_workflow)
    with TestClient(application) as client:
        response = upload(client)
        assert response.status_code == 500
        assert response.json()["detail"] == "The configured workflow is invalid."
        assert application.state.run_manager.records == {}
        assert not (tmp_path / "runs").exists()


def test_csv_validation_runs_off_the_api_event_loop(client, monkeypatch):
    entered, release = ThreadEvent(), ThreadEvent()
    original_validate = main_module.validate_sales_csv

    def held_validation(content):
        entered.set()
        if not release.wait(3):
            raise RuntimeError("Test failed to release validation")
        return original_validate(content)

    monkeypatch.setattr(main_module, "validate_sales_csv", held_validation)
    with ThreadPoolExecutor(max_workers=1) as worker:
        request = worker.submit(upload, client)
        try:
            assert entered.wait(3)
            # The upload remains inside validation while another API call works.
            assert client.get("/runs/unknown").status_code == 404
            assert not release.is_set()
        finally:
            release.set()
        accepted = request.result(timeout=5)
    assert accepted.status_code == 202
    settle(client, accepted.json()["run_id"])
