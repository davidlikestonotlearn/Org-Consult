import asyncio

import pytest

from app.scheduler import InvalidGraph, Scheduler, TaskSpec


def test_independent_tasks_overlap_and_writer_waits_for_both_outputs():
    async def scenario():
        started_a, started_b = asyncio.Event(), asyncio.Event()
        release_a, release_b = asyncio.Event(), asyncio.Event()
        completed_a, writer_started = asyncio.Event(), asyncio.Event()

        async def first(inputs):
            assert inputs == {}
            started_a.set()
            await release_a.wait()
            return {"value": "a"}

        async def second(inputs):
            started_b.set()
            await release_b.wait()
            return {"value": "b"}

        async def writer(inputs):
            writer_started.set()
            assert inputs == {"a": {"value": "a"}, "b": {"value": "b"}}
            return {"joined": True}

        async def observe(task_id, result):
            if task_id == "a" and result.status == "completed":
                completed_a.set()

        scheduler = Scheduler((
            TaskSpec("writer", ("a", "b"), writer),
            TaskSpec("a", (), first),
            TaskSpec("b", (), second),
        ))
        running = asyncio.create_task(scheduler.run(observe))
        await asyncio.wait_for(asyncio.gather(started_a.wait(), started_b.wait()), 3)
        assert not writer_started.is_set()
        release_a.set()
        await asyncio.wait_for(completed_a.wait(), 3)
        assert not writer_started.is_set()
        release_b.set()
        result = await asyncio.wait_for(running, 3)
        assert result.status == "completed"
        assert writer_started.is_set()
        assert result.tasks["writer"].output == {"joined": True}

    asyncio.run(scenario())


def test_different_graph_starts_ready_branch_without_waiting_for_unrelated_root():
    async def scenario():
        roots_started = [asyncio.Event(), asyncio.Event()]
        release_fast, release_slow = asyncio.Event(), asyncio.Event()
        branch_started = asyncio.Event()

        async def fast(inputs):
            roots_started[0].set()
            await release_fast.wait()
            return {"number": 7}

        async def slow(inputs):
            roots_started[1].set()
            await release_slow.wait()
            return {"number": 9}

        async def branch(inputs):
            assert inputs == {"seed": {"number": 7}}
            branch_started.set()
            return {"number": 14}

        async def join(inputs):
            assert set(inputs) == {"branch", "unrelated"}
            return {"number": inputs["branch"]["number"] + inputs["unrelated"]["number"]}

        scheduler = Scheduler((
            TaskSpec("seed", (), fast),
            TaskSpec("unrelated", (), slow),
            TaskSpec("branch", ("seed",), branch),
            TaskSpec("join", ("branch", "unrelated"), join),
        ))
        running = asyncio.create_task(scheduler.run())
        await asyncio.wait_for(asyncio.gather(*(event.wait() for event in roots_started)), 3)
        release_fast.set()
        await asyncio.wait_for(branch_started.wait(), 3)
        assert not release_slow.is_set()
        assert not running.done()
        release_slow.set()
        result = await asyncio.wait_for(running, 3)
        assert result.status == "completed"
        assert result.tasks["join"].output == {"number": 23}

    asyncio.run(scenario())


@pytest.mark.parametrize("definition", ["cycle", "unknown", "duplicate", "duplicate_dependency", "empty", "bad_id", "not_callable", "bad_timeout", "infinite_timeout", "bool_timeout"])
def test_invalid_graph_rejected_before_any_work(definition):
    called = []

    async def task(inputs):
        called.append(True)
        return {}

    graphs = {
        "cycle": [TaskSpec("a", ("b",), task), TaskSpec("b", ("a",), task)],
        "unknown": [TaskSpec("a", ("missing",), task)],
        "duplicate": [TaskSpec("a", (), task), TaskSpec("a", (), task)],
        "duplicate_dependency": [TaskSpec("a", (), task), TaskSpec("b", ("a", "a"), task)],
        "empty": [],
        "bad_id": [TaskSpec("../secret", (), task)],
        "not_callable": [TaskSpec("a", (), None)],
        "bad_timeout": [TaskSpec("a", (), task, 0)],
        "infinite_timeout": [TaskSpec("a", (), task, float("inf"))],
        "bool_timeout": [TaskSpec("a", (), task, True)],
    }
    with pytest.raises(InvalidGraph):
        Scheduler(graphs[definition])
    assert called == []


def test_failure_skips_all_descendants_but_waits_for_running_sibling():
    async def scenario():
        failed, sibling_started, release_sibling = asyncio.Event(), asyncio.Event(), asyncio.Event()
        unexpected = []

        async def broken(inputs):
            await sibling_started.wait()
            raise RuntimeError("secret API key and raw data must not be exposed")

        async def sibling(inputs):
            sibling_started.set()
            await release_sibling.wait()
            return {"finished": True}

        async def descendant(inputs):
            unexpected.append(True)
            return {}

        async def observe(task_id, result):
            if task_id == "broken" and result.status == "failed":
                failed.set()

        scheduler = Scheduler((
            TaskSpec("broken", (), broken),
            TaskSpec("sibling", (), sibling),
            TaskSpec("child", ("broken",), descendant),
            TaskSpec("grandchild", ("child",), descendant),
        ))
        running = asyncio.create_task(scheduler.run(observe))
        await asyncio.wait_for(failed.wait(), 3)
        assert not running.done()
        release_sibling.set()
        result = await asyncio.wait_for(running, 3)
        assert result.status == "failed"
        assert result.tasks["broken"].error_code == "task_failed"
        assert result.tasks["sibling"].status == "completed"
        assert result.tasks["child"].status == result.tasks["grandchild"].status == "skipped"
        assert unexpected == []

    asyncio.run(scenario())


@pytest.mark.parametrize("also_fail", [False, True])
def test_timeout_cleanup_and_failure_precedence(also_fail):
    async def scenario():
        cleaned = asyncio.Event()

        async def never_finishes(inputs):
            try:
                await asyncio.Event().wait()
            finally:
                cleaned.set()

        async def failing(inputs):
            raise ValueError("sensitive failure")

        async def dependent(inputs):
            pytest.fail("A timed-out dependency cannot unlock this task")

        tasks = [TaskSpec("timeout", (), never_finishes, 0.01), TaskSpec("blocked", ("timeout",), dependent)]
        if also_fail:
            tasks.append(TaskSpec("failure", (), failing))
        result = await Scheduler(tasks).run()
        assert cleaned.is_set()
        assert result.tasks["timeout"].status == "timed_out"
        assert result.tasks["blocked"].status == "skipped"
        assert result.status == ("failed" if also_fail else "timed_out")

    asyncio.run(scenario())


@pytest.mark.parametrize("output", [None, [], "bad", {"bad": float("nan")}, {"bad": {1, 2}}, {"large": "x" * 65_536}])
def test_invalid_outputs_fail_and_are_not_passed_to_dependents(output):
    async def scenario():
        async def invalid(inputs):
            return output

        async def blocked(inputs):
            pytest.fail("Invalid output must not reach a child")

        result = await Scheduler((TaskSpec("invalid", (), invalid), TaskSpec("child", ("invalid",), blocked))).run()
        assert result.status == "failed"
        assert result.tasks["invalid"].error_code == "invalid_output"
        assert result.tasks["invalid"].output is None
        assert result.tasks["child"].status == "skipped"

    asyncio.run(scenario())


def test_dependency_outputs_are_copied_and_only_direct_dependencies_are_passed():
    async def scenario():
        async def first(inputs):
            return {"items": [1]}

        async def middle(inputs):
            inputs["first"]["items"].append(2)
            return {"items": inputs["first"]["items"]}

        async def last(inputs):
            assert inputs == {"middle": {"items": [1, 2]}}
            return {"ok": True}

        scheduler = Scheduler((TaskSpec("first", (), first), TaskSpec("middle", ("first",), middle), TaskSpec("last", ("middle",), last)))
        for _ in range(2):
            result = await scheduler.run()
            assert result.status == "completed"
            assert result.tasks["first"].output == {"items": [1]}

    asyncio.run(scenario())


def test_task_local_cancelled_error_is_failure_and_does_not_cancel_sibling():
    async def scenario():
        sibling_started, release_sibling, cancellation_failed = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def locally_cancelled(inputs):
            await sibling_started.wait()
            raise asyncio.CancelledError

        async def sibling(inputs):
            sibling_started.set()
            await release_sibling.wait()
            return {"finished": True}

        async def blocked(inputs):
            pytest.fail("A failed prerequisite must block this task")

        async def observe(task_id, result):
            if task_id == "cancelled" and result.status == "failed":
                cancellation_failed.set()

        scheduler = Scheduler((TaskSpec("cancelled", (), locally_cancelled), TaskSpec("sibling", (), sibling), TaskSpec("child", ("cancelled",), blocked)))
        running = asyncio.create_task(scheduler.run(observe))
        await asyncio.wait_for(cancellation_failed.wait(), 3)
        assert not running.done()
        release_sibling.set()
        result = await asyncio.wait_for(running, 3)
        assert result.status == "failed"
        assert result.tasks["cancelled"].error_code == "task_cancelled"
        assert result.tasks["sibling"].status == "completed"
        assert result.tasks["child"].status == "skipped"

    asyncio.run(scenario())


def test_external_scheduler_cancellation_cleans_started_tasks_and_skips_pending():
    async def scenario():
        started, cleaned = asyncio.Event(), asyncio.Event()
        observed = {}

        async def held(inputs):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cleaned.set()

        async def child(inputs):
            pytest.fail("Interrupted work cannot unlock this task")

        async def observe(task_id, result):
            observed[task_id] = result

        running = asyncio.create_task(Scheduler((TaskSpec("held", (), held), TaskSpec("child", ("held",), child))).run(observe))
        await asyncio.wait_for(started.wait(), 3)
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running
        assert cleaned.is_set()
        assert observed["held"].status == "failed"
        assert observed["child"].status == "skipped"

    asyncio.run(scenario())
