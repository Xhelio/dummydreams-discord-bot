"""Tracked background tasks for the Discord asyncio runtime.

``asyncio.create_task`` keeps no strong reference to the task. A long-running
loop can therefore be garbage-collected mid-flight, and an exception raised by
a fire-and-forget task is only printed by the loop's default handler (if at
all). :class:`TaskSupervisor` keeps a reference per name, logs failures, and
restarts long-running loops with exponential backoff.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable, Dict

log = logging.getLogger("bot.tasks")


class TaskSupervisor:
    """Own the lifetime of background asyncio tasks."""

    def __init__(self) -> None:
        self._tasks: Dict[str, asyncio.Task] = {}
        self._closing = False

    @property
    def tasks(self) -> Dict[str, asyncio.Task]:
        return dict(self._tasks)

    def spawn(
        self,
        name: str,
        coro_factory: Callable[[], Awaitable[Any]],
        *,
        restart: bool = False,
        backoff: float = 5.0,
        max_backoff: float = 60.0,
    ) -> asyncio.Task:
        """Start a task named *name*.

        ``coro_factory`` must be a zero-argument callable that returns a fresh
        coroutine every time it is called (a coroutine object cannot be awaited
        twice). With ``restart=True`` the supervisor restarts the factory after
        it returns or raises, waiting with exponential backoff.
        """
        if self._closing:
            raise RuntimeError("TaskSupervisor is shutting down.")

        existing = self._tasks.get(name)
        if existing is not None and not existing.done():
            log.warning("[Tasks] %s is already running; replacing it.", name)
            existing.cancel()

        task = asyncio.create_task(
            self._run(name, coro_factory, restart, backoff, max_backoff),
            name=name,
        )
        self._tasks[name] = task
        task.add_done_callback(lambda finished: self._on_done(name, finished))
        log.info("[Tasks] Started %s (restart=%s).", name, restart)
        return task

    async def _run(
        self,
        name: str,
        coro_factory: Callable[[], Awaitable[Any]],
        restart: bool,
        backoff: float,
        max_backoff: float,
    ) -> None:
        delay = max(0.1, float(backoff))
        while not self._closing:
            try:
                await coro_factory()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("[Tasks] %s failed.", name)
                if not restart:
                    return
            else:
                if not restart:
                    return
                log.warning("[Tasks] %s exited; restarting in %.1fs.", name, delay)

            if self._closing:
                return
            await asyncio.sleep(delay)
            delay = min(delay * 2, max(0.1, float(max_backoff)))

    def _on_done(self, name: str, task: asyncio.Task) -> None:
        if self._tasks.get(name) is task:
            self._tasks.pop(name, None)
        if task.cancelled():
            log.info("[Tasks] %s cancelled.", name)
            return
        exc = task.exception()
        if exc is not None:
            # ``_run`` already logs failures for restart=False, but this keeps
            # an unexpected escape visible at shutdown boundaries.
            log.error("[Tasks] %s finished with an error: %r", name, exc)

    async def shutdown(self, timeout: float = 10.0) -> None:
        """Cancel every task and wait briefly for them to stop."""
        self._closing = True
        tasks = [t for t in self._tasks.values() if not t.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=timeout)
        self._tasks.clear()
        log.info("[Tasks] Supervisor stopped (%d task(s)).", len(tasks))


supervisor = TaskSupervisor()
