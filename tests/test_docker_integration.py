import asyncio
import json
import struct
import tempfile
import time
import zlib
from pathlib import Path
from uuid import uuid4

import docker
import pytest
from docker.errors import NotFound
from fastapi.testclient import TestClient

from app.docker_engine import CHART_FILES, IMAGE, MEMORY_BYTES, SCRATCH_BYTES, DockerExecutionEngine, DockerToolError
from app.main import create_app
from app.validation import MAX_UNITS, validate_sales_csv
from app.workflows import materialize_input

pytestmark = pytest.mark.docker
SAMPLE = Path(__file__).resolve().parents[1] / "sample_data" / "sales.csv"


@pytest.fixture(scope="session")
def daemon():
    # Deliberately fail rather than skip: a missing prerequisite cannot establish
    # that Docker isolation or the phase's actual tools work.
    client = docker.from_env(timeout=3)
    client.ping()
    client.images.get(IMAGE)
    yield client
    client.close()


@pytest.fixture
def prepared(tmp_path, daemon):
    materialize_input(validate_sales_csv(SAMPLE.read_bytes()), tmp_path)
    return tmp_path


def assert_removed(daemon, container_id):
    with pytest.raises(NotFound):
        daemon.containers.get(container_id)


def assert_png(path):
    content = path.read_bytes()
    assert content[:8] == b"\x89PNG\r\n\x1a\n" and len(content) > 1000
    assert struct.unpack(">II", content[16:24]) == (900, 500)
    compressed = bytearray()
    position = 8
    while position < len(content):
        length = struct.unpack(">I", content[position:position + 4])[0]
        if content[position + 4:position + 8] == b"IDAT":
            compressed.extend(content[position + 8:position + 8 + length])
        position += length + 12
    # A readable PNG with varied decompressed pixel data, not an empty/blank file.
    assert len(set(zlib.decompress(compressed))) > 10


def assert_sample_metrics(metrics):
    assert metrics["row_count"] == 10
    assert metrics["total_revenue_cents"] == 685_150
    assert metrics["total_units_sold"] == 28
    assert metrics["monthly_revenue_cents"] == {"2026-01": 210_050, "2026-02": 205_075, "2026-03": 270_025}
    assert metrics["revenue_by_product_cents"] == {"Keyboard": 40_000, "Laptop": 510_000, "Monitor": 135_150}
    assert metrics["revenue_by_region_cents"] == {"East": 340_075, "West": 345_075}
    assert metrics["best_products"] == ["Laptop"] and metrics["worst_products"] == ["Keyboard"]
    assert metrics["best_regions"] == ["West"] and metrics["worst_regions"] == ["East"]
    assert metrics["currency"] == "unspecified"


def test_actual_tools_run_in_separate_containers_with_exact_shared_metrics_and_three_pngs(prepared, daemon):
    async def scenario():
        engine = DockerExecutionEngine()
        return await asyncio.gather(
            engine.run_tool("analysis", prepared / "input", prepared / "analyst"),
            engine.run_tool("charts", prepared / "input", prepared / "visualizer"),
        )

    analyst, visualizer = asyncio.run(scenario())
    assert analyst["data"] == visualizer["data"]
    assert_sample_metrics(analyst["data"])
    assert analyst["audit"]["container_id"] != visualizer["audit"]["container_id"]
    for result in (analyst, visualizer):
        assert result["audit"]["cleanup"]["removed"] is True
        assert_removed(daemon, result["audit"]["container_id"])
    for filename in CHART_FILES:
        assert_png(prepared / "visualizer" / "charts" / filename)


def test_zero_ties_missing_months_extreme_dates_literal_labels_and_large_unit_totals(tmp_path, daemon):
    import csv
    import io

    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(("date", "product", "region", "revenue", "units_sold"))
    duplicate = ("0001-01-01", "NA", "NA", "0", str(MAX_UNITS))
    writer.writerows((duplicate, duplicate, ("9999-12-31", " B ", "West", "0", "0"), ("2026-03-01", "line\nbreak", "West", "0", "0"), ("2026-03-02", "$x_{$", "$r_{$", "0", "0")))
    materialize_input(validate_sales_csv(buffer.getvalue().encode()), tmp_path)
    result = asyncio.run(DockerExecutionEngine().run_tool("charts", tmp_path / "input", tmp_path / "visualizer"))
    metrics = result["data"]
    assert metrics["row_count"] == 5 and metrics["total_revenue_cents"] == 0
    assert metrics["total_units_sold"] == 2 * MAX_UNITS
    assert list(metrics["monthly_revenue_cents"]) == ["0001-01", "2026-03", "9999-12"]
    assert metrics["best_products"] == metrics["worst_products"] == [" B ", "$x_{$", "NA", "line\nbreak"]
    assert metrics["best_regions"] == metrics["worst_regions"] == ["$r_{$", "NA", "West"]
    assert "growth" not in metrics
    for filename in CHART_FILES:
        assert_png(tmp_path / "visualizer" / "charts" / filename)
    assert_removed(daemon, result["audit"]["container_id"])


def test_actual_restrictions_and_filesystem_network_scratch_enforcement(prepared, daemon, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "must-not-enter-container")
    original = (prepared / "input" / "sales.csv").read_bytes()
    result = asyncio.run(DockerExecutionEngine().run_tool("probe", prepared / "input", prepared / "probe"))
    probe, audit = result["data"], result["audit"]
    assert probe["uid"] == 10001
    assert not probe["root_writable"] and not probe["input_writable"]
    assert probe["output_writable"] and not probe["network_access"]
    assert probe["scratch_bytes"] == SCRATCH_BYTES and probe["scratch_enforced"]
    assert not probe["docker_socket_present"]
    assert "GEMINI_API_KEY" not in probe["environment_keys"]
    restrictions = audit["restrictions"]
    assert restrictions["user"] == "10001:10001"
    assert restrictions["network"] == "none" and restrictions["read_only"]
    assert restrictions["nano_cpus"] == 500_000_000
    assert restrictions["memory_bytes"] == restrictions["memory_swap_bytes"] == MEMORY_BYTES
    assert restrictions["pids_limit"] == 64 and restrictions["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in restrictions["security_opt"]
    assert {mount["destination"]: mount["read_write"] for mount in restrictions["mounts"]} == {"/input": False, "/output": True}
    assert (prepared / "input" / "sales.csv").read_bytes() == original
    assert_removed(daemon, audit["container_id"])


@pytest.mark.parametrize("tool,error_code", [("timeout", "tool_timeout"), ("crash", "tool_failed"), ("oom", "memory_exceeded")])
def test_actual_timeout_crash_and_memory_enforcement_leave_no_container(prepared, daemon, tool, error_code):
    output = prepared / tool
    expected_exception = TimeoutError if tool == "timeout" else DockerToolError
    with pytest.raises(expected_exception):
        asyncio.run(DockerExecutionEngine().run_tool(tool, prepared / "input", output, timeout_seconds=0.3 if tool == "timeout" else 30))
    audit = json.loads((output / "audit.json").read_text())
    assert audit["error_code"] == error_code and audit["cleanup"]["removed"]
    if tool == "oom":
        assert audit["oom_killed"] is True and audit["exit_code"] != 0
    assert_removed(daemon, audit["container_id"])


def test_actual_cancellation_removes_owned_container_before_propagating(prepared, daemon):
    async def scenario():
        before = {container.id for container in await asyncio.to_thread(daemon.containers.list, filters={"label": "org-consult.managed=true"})}
        task = asyncio.create_task(DockerExecutionEngine().run_tool("timeout", prepared / "input", prepared / "cancelled"))
        deadline = time.monotonic() + 15
        created = set()
        while time.monotonic() < deadline:
            containers = await asyncio.to_thread(daemon.containers.list, filters={"label": "org-consult.managed=true"})
            created = {container.id for container in containers} - before
            if created:
                break
            await asyncio.sleep(0.05)
        assert created, "The real diagnostic container never started"
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        for container_id in created:
            assert_removed(daemon, container_id)
        audit = json.loads((prepared / "cancelled" / "audit.json").read_text())
        assert audit["cleanup"]["removed"]

    asyncio.run(scenario())


def test_actual_api_dag_produces_metrics_and_charts_but_no_ai_or_report(tmp_path, daemon):
    application = create_app(log_root=tmp_path / "runs")
    with TestClient(application) as client:
        response = client.post("/runs", files={"file": ("../../sales.csv", SAMPLE.read_bytes(), "text/csv")})
        assert response.status_code == 202
        accepted = response.json()
        assert accepted["execution_mode"] == "docker_tools" and accepted["simulated"] is False
        assert accepted["ai_enabled"] is False and accepted["writer_simulated"] is True and accepted["report_ready"] is False
        assert client.get(accepted["status_url"]).json()["status"] in {"pending", "running"}

        async def settle():
            await asyncio.wait_for(application.state.run_manager.records[accepted["run_id"]].background, 100)

        client.portal.call(settle)
        result = client.get(accepted["status_url"]).json()
        assert result["status"] == "completed"
        assert_sample_metrics(result["agents"]["analyst"]["output"]["metrics"])
        assert result["agents"]["writer"]["output"]["simulated"] is True
        events = client.get(accepted["logs_url"]).json()["events"]
        positions = {(entry["task_id"], entry["status"]): index for index, entry in enumerate(events) if entry["task_id"] is not None}
        assert max(positions[("analyst", "running")], positions[("visualizer", "running")]) < min(positions[("analyst", "completed")], positions[("visualizer", "completed")])
        assert positions[("writer", "running")] > max(positions[("analyst", "completed")], positions[("visualizer", "completed")])
        run_dir = tmp_path / "runs" / accepted["run_id"]
        assert (run_dir / "input" / "sales.csv").exists()
        for artifact in result["agents"]["visualizer"]["output"]["charts"]:
            assert_png(run_dir / artifact)
        assert not list(run_dir.rglob("*.md")) and not list(run_dir.rglob("*.zip"))
        assert client.get(f"/runs/{accepted['run_id']}/download").status_code == 404
        for task_id in ("analyst", "visualizer"):
            assert_removed(daemon, result["agents"][task_id]["output"]["container"]["container_id"])


def test_charts_work_on_the_project_backed_bind_mount_and_cleanup_is_local(daemon):
    # tmp_path is on WSL's Linux filesystem. The actual application writes into
    # this project, which can live on a Windows-backed mount with different modes.
    project_root = Path(__file__).resolve().parents[1]
    artifact_root = (project_root / "runs").resolve()
    assert artifact_root.parent == project_root and artifact_root.name == "runs"
    assert "runs/" in (project_root / ".gitignore").read_text().splitlines()
    artifact_root.mkdir(exist_ok=True)
    prefix = f"test-docker-{uuid4().hex}-"
    with tempfile.TemporaryDirectory(prefix=prefix, dir=artifact_root) as directory:
        run_dir = Path(directory).resolve()
        assert run_dir.parent == artifact_root and run_dir.name.startswith(prefix)
        materialize_input(validate_sales_csv(SAMPLE.read_bytes()), run_dir)
        result = asyncio.run(DockerExecutionEngine().run_tool("charts", run_dir / "input", run_dir / "visualizer"))
        assert_sample_metrics(result["data"])
        for filename in CHART_FILES:
            assert_png(run_dir / "visualizer" / "charts" / filename)
        assert_removed(daemon, result["audit"]["container_id"])
    assert not run_dir.exists()
