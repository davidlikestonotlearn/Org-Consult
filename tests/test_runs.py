import asyncio
import json
import threading

import pytest

import app.runs as run_module
from app.runs import RunBusy, RunManager
from app.scheduler import TaskSpec
from app.validation import validate_sales_csv
from app.workflows import simulated_sales_workflow


def valid_rows():
    return validate_sales_csv(b"date,product,region,revenue,units_sold\n2026-01-01,Laptop,West,1200,2\n")


def test_mid_run_logging_failure_settles_siblings_and_releases_admission(tmp_path, monkeypatch):
    async def scenario():
        starts = [asyncio.Event(), asyncio.Event()]
        release = asyncio.Event()
        finished = []
        original_append = run_module.append_event
        write_count = 0

        def unreliable_append(path, event):
            nonlocal write_count
            write_count += 1
            if write_count == 3:
                raise OSError("SECRET_STORAGE_PATH should be sanitized")
            original_append(path, event)

        monkeypatch.setattr(run_module, "append_event", unreliable_append)

        def workflow(rows):
            async def first(inputs):
                starts[0].set()
                await release.wait()
                finished.append("a")
                return {"simulated": True}

            async def second(inputs):
                starts[1].set()
                await release.wait()
                finished.append("b")
                return {"simulated": True}

            return (TaskSpec("first", (), first), TaskSpec("second", (), second))

        manager = RunManager(tmp_path, workflow)
        record = await manager.submit(valid_rows())
        await asyncio.wait_for(asyncio.gather(*(event.wait() for event in starts)), 3)
        assert record.log_failed
        assert record.status == "running"
        assert manager.active_run_id == record.run_id
        with pytest.raises(RunBusy):
            await manager.submit(valid_rows())
        release.set()
        await asyncio.wait_for(record.background, 3)
        assert sorted(finished) == ["a", "b"]
        assert record.status == "failed" and record.error_code == "logging_failed"
        assert all(task.status == "completed" for task in record.tasks.values())
        assert manager.active_run_id is None
        assert "SECRET_STORAGE_PATH" not in json.dumps(record.events)
        next_record = await manager.submit(valid_rows())
        await asyncio.wait_for(next_record.background, 3)
        assert next_record.status == "completed"
        await manager.shutdown()

    asyncio.run(scenario())


def test_final_log_write_failure_cannot_publish_a_completed_run(tmp_path, monkeypatch):
    async def scenario():
        original_append = run_module.append_event

        def fail_completion(path, event):
            if event["task_id"] is None and event["status"] == "completed":
                raise OSError("sensitive path")
            original_append(path, event)

        monkeypatch.setattr(run_module, "append_event", fail_completion)

        def workflow(rows):
            async def task(inputs):
                return {"simulated": True}

            return (TaskSpec("task", (), task),)

        manager = RunManager(tmp_path, workflow)
        record = await manager.submit(valid_rows())
        await record.background
        assert record.status == "failed"
        assert record.events[-1]["event"] == "run_state"
        assert record.events[-1]["status"] == "failed"
        assert manager.active_run_id is None
        assert "sensitive path" not in json.dumps(record.events)

    asyncio.run(scenario())


def test_graceful_shutdown_waits_for_work_and_rejects_new_admission(tmp_path):
    async def scenario():
        started, release, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()

        def workflow(rows):
            async def task(inputs):
                started.set()
                await release.wait()
                finished.set()
                return {"simulated": True}

            return (TaskSpec("task", (), task),)

        manager = RunManager(tmp_path, workflow)
        record = await manager.submit(valid_rows())
        await asyncio.wait_for(started.wait(), 3)
        shutdown = asyncio.create_task(manager.shutdown())
        await asyncio.sleep(0)  # Let shutdown set its admission flag; no elapsed-time assertion.
        assert manager.closing and not shutdown.done()
        with pytest.raises(RunBusy):
            await manager.submit(valid_rows())
        release.set()
        await asyncio.wait_for(shutdown, 3)
        assert finished.is_set() and record.status == "completed"
        assert manager.active_run_id is None

    asyncio.run(scenario())


def test_log_io_does_not_block_the_event_loop(tmp_path, monkeypatch):
    async def scenario():
        writing, release_write = threading.Event(), threading.Event()
        original_append = run_module.append_event

        def held_append(path, event):
            writing.set()
            if not release_write.wait(3):
                raise OSError("test failed to release log writer")
            original_append(path, event)

        monkeypatch.setattr(run_module, "append_event", held_append)

        def workflow(rows):
            async def task(inputs):
                return {"simulated": True}

            return (TaskSpec("task", (), task),)

        manager = RunManager(tmp_path, workflow)
        record = await manager.submit(valid_rows())
        assert await asyncio.to_thread(writing.wait, 3)
        # The log thread is still held while this coroutine can inspect state.
        assert record.status == "pending" and not record.background.done()
        assert manager.snapshot(record.run_id)["status"] == "pending"
        release_write.set()
        await asyncio.wait_for(record.background, 3)
        assert record.status == "completed"

    asyncio.run(scenario())


def test_external_background_cancellation_settles_states_and_releases_capacity(tmp_path):
    async def scenario():
        started, cleaned = asyncio.Event(), asyncio.Event()

        def workflow(rows):
            async def held(inputs):
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cleaned.set()

            async def child(inputs):
                pytest.fail("An interrupted prerequisite must not unlock a child")

            return (TaskSpec("held", (), held), TaskSpec("child", ("held",), child))

        manager = RunManager(tmp_path, workflow)
        record = await manager.submit(valid_rows())
        await asyncio.wait_for(started.wait(), 3)
        record.background.cancel()
        with pytest.raises(asyncio.CancelledError):
            await record.background
        assert cleaned.is_set()
        assert record.status == "failed"
        assert record.tasks["held"].status == "failed"
        assert record.tasks["child"].status == "skipped"
        assert manager.active_run_id is None

    asyncio.run(scenario())


def test_default_workflow_has_three_simulated_roles_and_no_business_artifacts(tmp_path):
    async def scenario():
        manager = RunManager(tmp_path, simulated_sales_workflow)
        record = await manager.submit(valid_rows())
        await asyncio.wait_for(record.background, 5)
        assert record.status == "completed"
        assert set(record.tasks) == {"analyst", "visualizer", "writer"}
        assert all(task.output["simulated"] is True for task in record.tasks.values())
        assert record.tasks["analyst"].output["row_count"] == 1
        assert record.tasks["writer"].output["received_from"] == ["analyst", "visualizer"]
        files = [path for path in tmp_path.rglob("*") if path.is_file()]
        assert [path.name for path in files] == ["logs.jsonl"]

    asyncio.run(scenario())
