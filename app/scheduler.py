"""A small reusable scheduler: dependencies decide when asynchronous tasks run."""

import asyncio
import copy
import json
import math
import re
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

TaskFunction = Callable[[dict[str, dict[str, Any]]], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class TaskSpec:
    task_id: str
    dependencies: tuple[str, ...]
    execute: TaskFunction
    timeout_seconds: float = 30.0


@dataclass
class TaskResult:
    status: str = "pending"
    output: dict[str, Any] | None = None
    error_code: str | None = None


@dataclass
class ExecutionResult:
    status: str
    tasks: dict[str, TaskResult]


TaskObserver = Callable[[str, TaskResult], Awaitable[None]]


class InvalidGraph(ValueError):
    """The task definitions cannot form an executable DAG."""


class InvalidOutput(ValueError):
    """A task did not return a bounded JSON object."""


class TaskFailure(Exception):
    """A task may provide a safe fixed error code without exposing its exception."""

    def __init__(self, code: str) -> None:
        if re.fullmatch(r"[a-z][a-z0-9_]{0,63}", code) is None:
            raise ValueError("Task error codes must be short identifiers.")
        self.code = code
        super().__init__(code)


class Scheduler:
    def __init__(self, tasks: Sequence[TaskSpec]) -> None:
        self.tasks = tuple(tasks)
        self.order = self._validate_graph()

    def _validate_graph(self) -> tuple[str, ...]:
        if not self.tasks:
            raise InvalidGraph("A workflow must contain at least one task.")
        by_id: dict[str, TaskSpec] = {}
        for task in self.tasks:
            if not isinstance(task, TaskSpec):
                raise InvalidGraph("Each task must be a TaskSpec.")
            if not isinstance(task.task_id, str) or re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", task.task_id) is None:
                raise InvalidGraph("Task IDs must be short identifiers starting with a letter.")
            if task.task_id in by_id:
                raise InvalidGraph("Task IDs must be unique.")
            if not isinstance(task.dependencies, tuple) or any(not isinstance(dep, str) for dep in task.dependencies):
                raise InvalidGraph("Dependencies must be a tuple of task IDs.")
            if len(set(task.dependencies)) != len(task.dependencies):
                raise InvalidGraph("A dependency may only appear once per task.")
            if not callable(task.execute):
                raise InvalidGraph("Tasks must provide an asynchronous execution function.")
            if (
                isinstance(task.timeout_seconds, bool)
                or not isinstance(task.timeout_seconds, (int, float))
                or not math.isfinite(task.timeout_seconds)
                or task.timeout_seconds <= 0
            ):
                raise InvalidGraph("Task timeouts must be finite positive seconds.")
            by_id[task.task_id] = task

        remaining: dict[str, int] = {}
        children: dict[str, list[str]] = {task_id: [] for task_id in by_id}
        for task in self.tasks:
            remaining[task.task_id] = len(task.dependencies)
            for dependency in task.dependencies:
                if dependency not in by_id:
                    raise InvalidGraph("A dependency refers to an unknown task.")
                children[dependency].append(task.task_id)

        # Kahn's algorithm removes ready nodes; leftovers identify a cycle.
        ready = deque(task_id for task_id, count in remaining.items() if count == 0)
        order: list[str] = []
        while ready:
            task_id = ready.popleft()
            order.append(task_id)
            for child in children[task_id]:
                remaining[child] -= 1
                if remaining[child] == 0:
                    ready.append(child)
        if len(order) != len(self.tasks):
            raise InvalidGraph("The workflow contains a dependency cycle.")
        return tuple(order)

    async def run(self, on_change: TaskObserver | None = None) -> ExecutionResult:
        by_id = {task.task_id: task for task in self.tasks}
        results = {task_id: TaskResult() for task_id in self.order}
        pending = set(self.order)
        running: dict[asyncio.Task[None], str] = {}

        async def notify(task_id: str) -> None:
            if on_change is not None:
                await on_change(task_id, results[task_id])

        async def execute(task: TaskSpec) -> None:
            result = results[task.task_id]
            result.status = "running"
            try:
                await notify(task.task_id)
                # Only successful direct dependencies are passed to the task.
                inputs = {dep: copy.deepcopy(results[dep].output) for dep in task.dependencies}
                async with asyncio.timeout(task.timeout_seconds):
                    output = await task.execute(inputs)
                if not isinstance(output, dict):
                    raise InvalidOutput
                try:
                    serialized = json.dumps(output, allow_nan=False)
                    if len(serialized.encode("utf-8")) > 64 * 1024:
                        raise InvalidOutput
                    result.output = json.loads(serialized)
                except (TypeError, ValueError, OverflowError, RecursionError) as error:
                    raise InvalidOutput from error
                result.status = "completed"
            except asyncio.CancelledError:
                # A task function can raise CancelledError itself. Treat that as
                # its own failure; true external cancellation must still propagate.
                result.status = "failed"
                result.error_code = "task_cancelled"
                if asyncio.current_task().cancelling():
                    await notify(task.task_id)
                    raise
            except TimeoutError:
                result.status = "timed_out"
                result.error_code = "task_timeout"
            except InvalidOutput:
                result.status = "failed"
                result.error_code = "invalid_output"
            except TaskFailure as error:
                result.status = "failed"
                result.error_code = error.code
            except Exception:
                result.status = "failed"
                result.error_code = "task_failed"
            await notify(task.task_id)

        try:
            while pending or running:
                for task_id in self.order:
                    if task_id not in pending:
                        continue
                    task = by_id[task_id]
                    dependency_states = [results[dep].status for dep in task.dependencies]
                    if any(status in {"failed", "timed_out", "skipped"} for status in dependency_states):
                        pending.remove(task_id)
                        results[task_id].status = "skipped"
                        results[task_id].error_code = "dependency_unsuccessful"
                        await notify(task_id)
                    elif all(status == "completed" for status in dependency_states):
                        pending.remove(task_id)
                        running[asyncio.create_task(execute(task))] = task_id
                if running:
                    finished, _ = await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)
                    for task in finished:
                        del running[task]
                        await task
        finally:
            # Protect callers from orphaned tasks if the scheduler is interrupted.
            for task in running:
                task.cancel()
            if running:
                await asyncio.gather(*running, return_exceptions=True)
            for task_id in self.order:
                if task_id in pending:
                    results[task_id].status = "skipped"
                    results[task_id].error_code = "execution_interrupted"
                    await notify(task_id)

        states = {result.status for result in results.values()}
        status = "failed" if "failed" in states else "timed_out" if "timed_out" in states else "completed"
        return ExecutionResult(status=status, tasks=results)
