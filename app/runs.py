"""In-process run admission and local event logs; no queue or restart recovery."""

import asyncio
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.scheduler import Scheduler, TaskResult, TaskSpec
from app.docker_engine import DockerExecutionEngine
from app.validation import SalesRow
from app.workflows import docker_sales_workflow, materialize_input

WorkflowFactory = Callable[[list[SalesRow]], Sequence[TaskSpec]]


class RunBusy(Exception):
    """This single-process backend already has active work or is shutting down."""


@dataclass
class RunRecord:
    run_id: str
    row_count: int
    execution_mode: str = "simulated"
    status: str = "pending"
    tasks: dict[str, TaskResult] = field(default_factory=dict)
    events: list[dict] = field(default_factory=list)
    error_code: str | None = None
    log_failed: bool = False
    log_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    background: asyncio.Task[None] | None = None


def append_event(path: Path, event: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, allow_nan=False) + "\n")


class RunManager:
    def __init__(
        self, log_root: Path, workflow_factory: WorkflowFactory | None = None,
        docker_engine: DockerExecutionEngine | None = None,
    ) -> None:
        self.log_root = Path(log_root)
        self.workflow_factory = workflow_factory
        self.docker_engine = docker_engine or DockerExecutionEngine()
        self.records: dict[str, RunRecord] = {}
        self.active_run_id: str | None = None
        self.closing = False

    async def submit(self, rows: list[SalesRow]) -> RunRecord:
        if self.closing or self.active_run_id is not None:
            raise RunBusy
        run_id = str(uuid4())
        use_docker = self.workflow_factory is None
        tasks = (
            docker_sales_workflow(self.log_root / run_id, self.docker_engine)
            if use_docker else self.workflow_factory(rows)
        )
        scheduler = Scheduler(tasks)
        record = RunRecord(
            run_id=run_id,
            row_count=len(rows),
            execution_mode="docker_tools" if use_docker else "simulated",
            tasks={task_id: TaskResult() for task_id in scheduler.order},
        )
        # No await separates checking capacity and reserving it on this event loop.
        self.active_run_id = record.run_id
        self.records[record.run_id] = record
        record.background = asyncio.create_task(self._execute(record, scheduler, rows if use_docker else None))
        return record

    async def _emit(
        self, record: RunRecord, event: str, status: str, task_id: str | None = None, error_code: str | None = None
    ) -> None:
        async with record.log_lock:
            entry = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "run_id": record.run_id,
                "task_id": task_id,
                "event": event,
                "status": status,
            }
            if error_code is not None:
                entry["error_code"] = error_code
            record.events.append(entry)
            if not record.log_failed:
                try:
                    await asyncio.to_thread(append_event, self.log_root / record.run_id / "logs.jsonl", entry)
                except Exception:
                    record.log_failed = True
                    record.error_code = "logging_failed"
                    record.events.append({
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "run_id": record.run_id,
                        "task_id": None,
                        "event": "log_error",
                        "status": record.status,
                        "error_code": "logging_failed",
                    })

    async def _execute(self, record: RunRecord, scheduler: Scheduler, rows: list[SalesRow] | None = None) -> None:
        async def task_changed(task_id: str, result: TaskResult) -> None:
            record.tasks[task_id] = result
            await self._emit(record, "task_state", result.status, task_id, result.error_code)

        final_status = "failed"
        try:
            await self._emit(record, "run_state", "pending")
            if record.log_failed:
                for task_id, result in record.tasks.items():
                    result.status = "skipped"
                    result.error_code = "logging_failed"
                    await task_changed(task_id, result)
            else:
                record.status = "running"
                await self._emit(record, "run_state", "running")
                if rows is not None:
                    await asyncio.to_thread(materialize_input, rows, self.log_root / record.run_id)
                    rows = None
                result = await scheduler.run(task_changed)
                record.tasks = result.tasks
                final_status = "failed" if record.log_failed else result.status
        except asyncio.CancelledError:
            record.error_code = "orchestration_cancelled"
            for result in record.tasks.values():
                if result.status in {"pending", "running"}:
                    result.status = "skipped" if result.status == "pending" else "failed"
                    result.error_code = "orchestration_cancelled"
            raise
        except Exception:
            record.error_code = "orchestration_failed"
            for result in record.tasks.values():
                if result.status in {"pending", "running"}:
                    result.status = "skipped" if result.status == "pending" else "failed"
                    result.error_code = "orchestration_failed"
        finally:
            try:
                await self._emit(record, "run_state", final_status, error_code=record.error_code)
                if record.log_failed and final_status != "failed":
                    final_status = "failed"
                    await self._emit(record, "run_state", "failed", error_code=record.error_code)
            finally:
                record.status = "failed" if record.log_failed else final_status
                if self.active_run_id == record.run_id:
                    self.active_run_id = None

    def snapshot(self, run_id: str) -> dict:
        record = self.records[run_id]
        return {
            "run_id": record.run_id,
            "status": record.status,
            "row_count": record.row_count,
            "simulated": record.execution_mode == "simulated",
            "execution_mode": record.execution_mode,
            "ai_enabled": False,
            "writer_simulated": True,
            "report_ready": False,
            "error_code": record.error_code,
            "agents": {
                task_id: {"status": result.status, "output": result.output, "error_code": result.error_code}
                for task_id, result in record.tasks.items()
            },
        }

    async def shutdown(self) -> None:
        self.closing = True
        # All task definitions have finite timeouts; graceful shutdown settles work.
        background = [record.background for record in self.records.values() if record.background is not None]
        if background:
            await asyncio.gather(*background, return_exceptions=True)
