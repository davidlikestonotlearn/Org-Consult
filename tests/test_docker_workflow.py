import asyncio
import json

from app.docker_engine import DockerToolError
from app.runs import RunManager
from app.validation import validate_sales_csv


def rows():
    return validate_sales_csv(b"date,product,region,revenue,units_sold\n2026-01-01,Laptop,West,1200,2\n")


def test_default_workflow_materializes_once_and_passes_separate_generated_paths(tmp_path):
    async def scenario():
        calls = []
        starts = {"analysis": asyncio.Event(), "charts": asyncio.Event()}

        class FakeEngine:
            async def run_tool(self, tool, input_dir, output_dir):
                assert validate_sales_csv((input_dir / "sales.csv").read_bytes()) == rows()
                calls.append((tool, input_dir, output_dir))
                starts[tool].set()
                await asyncio.wait_for(asyncio.gather(*(event.wait() for event in starts.values())), 3)
                return {"data": {"total_revenue_cents": 120_000}, "audit": {"container_id": tool, "cleanup": {"removed": True}}}

        manager = RunManager(tmp_path, docker_engine=FakeEngine())
        record = await manager.submit(rows())
        await asyncio.wait_for(record.background, 5)
        assert record.status == "completed" and record.execution_mode == "docker_tools"
        snapshot = manager.snapshot(record.run_id)
        assert snapshot["simulated"] is False and snapshot["ai_enabled"] is False
        assert snapshot["writer_simulated"] is True and snapshot["report_ready"] is False
        expected_run = tmp_path / record.run_id
        assert {call[1] for call in calls} == {expected_run / "input"}
        assert {call[2] for call in calls} == {expected_run / "analyst", expected_run / "visualizer"}
        assert record.tasks["writer"].output["simulated"] is True

    asyncio.run(scenario())


def test_docker_failure_skips_writer_without_using_a_host_fallback(tmp_path):
    async def scenario():
        called = []

        class FailingEngine:
            async def run_tool(self, tool, input_dir, output_dir):
                called.append(tool)
                raise DockerToolError("image_missing")

        manager = RunManager(tmp_path, docker_engine=FailingEngine())
        record = await manager.submit(rows())
        await record.background
        assert sorted(called) == ["analysis", "charts"]
        assert record.status == "failed" and record.tasks["writer"].status == "skipped"
        assert record.tasks["analyst"].error_code == record.tasks["visualizer"].error_code == "image_missing"
        assert manager.active_run_id is None

    asyncio.run(scenario())


def test_input_materialization_failure_is_sanitized_and_releases_admission(tmp_path, monkeypatch):
    import app.runs as run_module

    async def scenario():
        def broken_input(rows, run_dir):
            raise OSError("SECRET source row")

        monkeypatch.setattr(run_module, "materialize_input", broken_input)
        manager = RunManager(tmp_path)
        record = await manager.submit(rows())
        await record.background
        assert record.status == "failed" and record.error_code == "orchestration_failed"
        assert all(task.status == "skipped" for task in record.tasks.values())
        assert manager.active_run_id is None and "SECRET" not in json.dumps(record.events)

    asyncio.run(scenario())
