import asyncio
import json
import threading
from unittest.mock import MagicMock

import pytest
from docker.errors import DockerException, ImageNotFound

from app.docker_engine import DockerExecutionEngine, DockerToolError, MEMORY_BYTES
from app.validation import validate_sales_csv
from app.workflows import materialize_input


def fake_client(mode="success"):
    client, container = MagicMock(), MagicMock()
    container.id = "f" * 64
    started = threading.Event()
    state = {"Running": mode == "held", "ExitCode": 137 if mode == "oom" else 7 if mode == "crash" else 0, "OOMKilled": mode == "oom", "StartedAt": "start", "FinishedAt": "finish"}

    def create(image, **kwargs):
        output_path = next(path for path, mount in kwargs["volumes"].items() if mount["bind"] == "/output")
        from pathlib import Path

        (Path(output_path) / "metrics.json").write_text('{"total_revenue_cents": 100}')
        container.attrs = {
            "Image": "sha256:fixed",
            "Config": {"User": kwargs["user"], "Env": ["PATH=/usr/bin"]},
            "HostConfig": {
                "NetworkMode": kwargs["network_mode"], "ReadonlyRootfs": kwargs["read_only"],
                "NanoCpus": kwargs["nano_cpus"], "Memory": kwargs["mem_limit"],
                "MemorySwap": kwargs["memswap_limit"], "PidsLimit": kwargs["pids_limit"],
                "CapDrop": kwargs["cap_drop"], "SecurityOpt": kwargs["security_opt"], "Tmpfs": kwargs["tmpfs"],
            },
            "State": state,
            "Mounts": [{"Destination": value["bind"], "RW": value["mode"] == "rw"} for value in kwargs["volumes"].values()],
        }
        return container

    def kill():
        state["Running"] = False
        state["ExitCode"] = 137

    client.containers.create.side_effect = create
    container.start.side_effect = started.set
    container.kill.side_effect = kill
    container.logs.return_value = b"SECRET must never appear in audit output"
    return client, container, started


def test_engine_configures_restrictions_collects_safe_audit_and_cleans_up(tmp_path, monkeypatch):
    client, container, _ = fake_client()
    monkeypatch.setenv("GEMINI_API_KEY", "SECRET")
    engine = DockerExecutionEngine(client_factory=lambda: client)
    result = asyncio.run(engine.run_tool("analysis", tmp_path / "input", tmp_path / "output"))
    kwargs = client.containers.create.call_args.kwargs
    assert kwargs["user"] == "10001:10001" and kwargs["network_mode"] == "none"
    assert kwargs["read_only"] is True and kwargs["nano_cpus"] == 500_000_000
    assert kwargs["mem_limit"] == kwargs["memswap_limit"] == MEMORY_BYTES
    assert kwargs["pids_limit"] == 64 and kwargs["cap_drop"] == ["ALL"]
    assert kwargs["security_opt"] == ["no-new-privileges:true"]
    assert len(kwargs["volumes"]) == 2
    assert {value["bind"]: value["mode"] for value in kwargs["volumes"].values()} == {"/input": "ro", "/output": "rw"}
    assert "environment" not in kwargs
    assert "docker.sock" not in str(kwargs)
    assert result["data"] == {"total_revenue_cents": 100}
    assert result["audit"]["cleanup"]["removed"] is True
    assert "SECRET" not in json.dumps(result["audit"])
    container.remove.assert_called_once_with(force=True)
    client.close.assert_called_once()
    client.images.pull.assert_not_called()


@pytest.mark.parametrize("case,expected", [("daemon", "docker_unavailable"), ("image", "image_missing"), ("crash", "tool_failed"), ("oom", "memory_exceeded"), ("start", "tool_failed")])
def test_safe_failure_codes_and_cleanup(tmp_path, case, expected):
    client, container, _ = fake_client(case)
    if case == "daemon":
        client.ping.side_effect = DockerException("SECRET daemon path")
    elif case == "image":
        client.images.get.side_effect = ImageNotFound("SECRET image location")
    elif case == "start":
        container.start.side_effect = DockerException("SECRET server response")
    engine = DockerExecutionEngine(client_factory=lambda: client)
    with pytest.raises(DockerToolError) as raised:
        asyncio.run(engine.run_tool("analysis", tmp_path / "input", tmp_path / "output"))
    assert raised.value.code == expected
    audit = json.loads((tmp_path / "output" / "audit.json").read_text())
    assert audit["error_code"] == expected and "SECRET" not in json.dumps(audit)
    if case not in {"daemon", "image"}:
        container.remove.assert_called_once_with(force=True)


def test_timeout_kills_and_removes_before_raising(tmp_path):
    client, container, _ = fake_client("held")
    engine = DockerExecutionEngine(client_factory=lambda: client)
    with pytest.raises(TimeoutError):
        asyncio.run(engine.run_tool("analysis", tmp_path / "input", tmp_path / "output", timeout_seconds=0.01))
    container.kill.assert_called_once()
    container.remove.assert_called_once_with(force=True)
    assert json.loads((tmp_path / "output" / "audit.json").read_text())["cleanup"]["removed"] is True


def test_cleanup_failure_takes_precedence_over_timeout(tmp_path):
    client, container, _ = fake_client("held")
    container.remove.side_effect = DockerException("SECRET cannot remove")
    engine = DockerExecutionEngine(client_factory=lambda: client)
    with pytest.raises(DockerToolError) as raised:
        asyncio.run(engine.run_tool("analysis", tmp_path / "input", tmp_path / "output", timeout_seconds=0.01))
    assert raised.value.code == "cleanup_failed"
    assert container.remove.call_count == 2


def test_cancellation_waits_for_worker_to_remove_container(tmp_path):
    async def scenario():
        client, container, started = fake_client("held")
        engine = DockerExecutionEngine(client_factory=lambda: client)
        task = asyncio.create_task(engine.run_tool("analysis", tmp_path / "input", tmp_path / "output"))
        assert await asyncio.to_thread(started.wait, 3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        container.kill.assert_called_once()
        container.remove.assert_called_once_with(force=True)
        assert json.loads((tmp_path / "output" / "audit.json").read_text())["cleanup"]["removed"] is True

    asyncio.run(scenario())


def test_create_error_still_looks_up_generated_name_for_cleanup(tmp_path):
    client, container, _ = fake_client()
    client.containers.create.side_effect = DockerException("creation response lost")
    container.attrs = {"Config": {}, "HostConfig": {}, "State": {"Running": False}}
    client.containers.get.return_value = container
    with pytest.raises(DockerToolError):
        asyncio.run(DockerExecutionEngine(client_factory=lambda: client).run_tool("analysis", tmp_path / "input", tmp_path / "output"))
    client.containers.get.assert_called_once()
    container.remove.assert_called_once_with(force=True)


def test_repeated_cancellation_cannot_abandon_in_progress_cleanup(tmp_path):
    async def scenario():
        client, container, started = fake_client("held")
        removing, release_remove, removed = threading.Event(), threading.Event(), threading.Event()

        def held_remove(**kwargs):
            removing.set()
            if not release_remove.wait(3):
                raise DockerException("test did not release cleanup")
            removed.set()

        container.remove.side_effect = held_remove
        task = asyncio.create_task(DockerExecutionEngine(client_factory=lambda: client).run_tool("analysis", tmp_path / "input", tmp_path / "output"))
        assert await asyncio.to_thread(started.wait, 3)
        task.cancel()
        assert await asyncio.to_thread(removing.wait, 3)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
        release_remove.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert removed.is_set()

    asyncio.run(scenario())


def test_unapproved_tool_never_contacts_docker(tmp_path):
    factory = MagicMock()
    with pytest.raises(DockerToolError) as raised:
        asyncio.run(DockerExecutionEngine(factory).run_tool("arbitrary-code", tmp_path, tmp_path))
    assert raised.value.code == "unsupported_tool"
    factory.assert_not_called()


def test_canonical_input_preserves_values_and_duplicates(tmp_path):
    rows = validate_sales_csv(b'date,product,region,revenue,units_sold\n2026-01-01,"Laptop, 15"" model",West,0.29,2\n2026-01-01,"Laptop, 15"" model",West,0.29,2\n')
    materialize_input(rows, tmp_path)
    canonical = (tmp_path / "input" / "sales.csv").read_bytes()
    assert validate_sales_csv(canonical) == rows
    assert len(validate_sales_csv(canonical)) == 2
