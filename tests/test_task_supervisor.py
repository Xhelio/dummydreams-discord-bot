"""Lifecycle tests for runtime.tasks.TaskSupervisor."""

import asyncio

from runtime.tasks import TaskSupervisor


def test_spawn_tracks_task_and_shutdown_cancels_it():
    async def scenario():
        supervisor = TaskSupervisor()
        started = asyncio.Event()

        async def loop_forever():
            started.set()
            await asyncio.sleep(3600)

        task = supervisor.spawn("loop", loop_forever, restart=True)
        await asyncio.wait_for(started.wait(), 2.0)
        assert "loop" in supervisor.tasks

        await supervisor.shutdown(timeout=2.0)
        assert task.done()
        assert supervisor.tasks == {}

    asyncio.run(scenario())


def test_one_shot_task_is_removed_when_finished():
    async def scenario():
        supervisor = TaskSupervisor()
        ran = asyncio.Event()

        async def once():
            ran.set()

        supervisor.spawn("once", once)
        await asyncio.wait_for(ran.wait(), 2.0)
        for _ in range(50):
            if "once" not in supervisor.tasks:
                break
            await asyncio.sleep(0.01)
        assert "once" not in supervisor.tasks
        await supervisor.shutdown(timeout=1.0)

    asyncio.run(scenario())


def test_restarting_task_is_restarted_after_failure():
    async def scenario():
        supervisor = TaskSupervisor()
        calls = []

        async def boom():
            calls.append(1)
            raise RuntimeError("boom")

        supervisor.spawn(
            "boom", boom, restart=True, backoff=0.01, max_backoff=0.01
        )
        for _ in range(100):
            if len(calls) >= 2:
                break
            await asyncio.sleep(0.01)
        assert len(calls) >= 2, "task was not restarted"
        await supervisor.shutdown(timeout=2.0)

    asyncio.run(scenario())


def test_spawn_after_shutdown_is_rejected():
    async def scenario():
        supervisor = TaskSupervisor()
        await supervisor.shutdown(timeout=1.0)

        async def once():
            return None

        try:
            supervisor.spawn("late", once)
        except RuntimeError:
            return
        raise AssertionError("spawn should fail after shutdown")

    asyncio.run(scenario())
