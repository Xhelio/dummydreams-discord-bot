import asyncio

import observer


def _set_limit(monkeypatch, value):
    monkeypatch.setattr(observer, "get_setting", lambda key, default="": str(value))


def _reset_slots():
    observer._OBSERVER_ACTIVE_SLOTS = 0
    observer._OBSERVER_SLOT_WAITERS.clear()


def test_limit_reads_setting_with_default_two_and_clamps(monkeypatch):
    monkeypatch.setattr(observer, "get_setting", lambda key, default="": default)
    assert observer.get_max_concurrent_observer_connections() == 2

    _set_limit(monkeypatch, 5)
    assert observer.get_max_concurrent_observer_connections() == 5

    _set_limit(monkeypatch, "not-a-number")
    assert observer.get_max_concurrent_observer_connections() == 2

    _set_limit(monkeypatch, 0)
    assert observer.get_max_concurrent_observer_connections() == 1

    _set_limit(monkeypatch, 500)
    assert observer.get_max_concurrent_observer_connections() == 50


def test_slot_gate_blocks_third_connection_and_wakes_on_release(monkeypatch):
    _set_limit(monkeypatch, 2)

    async def run_test():
        _reset_slots()
        try:
            await observer.acquire_observer_connection_slot("a", priority=True)
            await observer.acquire_observer_connection_slot("b", priority=True)
            assert observer.get_connection_slot_snapshot()["active"] == 2

            waiter = asyncio.create_task(
                observer.acquire_observer_connection_slot("c", priority=False)
            )
            await asyncio.sleep(0.05)
            assert not waiter.done()
            assert observer.get_connection_slot_snapshot()["waiting"] == 1

            await observer.release_observer_connection_slot()
            await asyncio.wait_for(waiter, timeout=2)
            snap = observer.get_connection_slot_snapshot()
            assert snap["active"] == 2
            assert snap["waiting"] == 0
        finally:
            _reset_slots()

    asyncio.run(run_test())


def test_slot_gate_prefers_priority_waiter_and_blocks_queue_jumping(monkeypatch):
    _set_limit(monkeypatch, 2)

    async def run_test():
        _reset_slots()
        try:
            await observer.acquire_observer_connection_slot("a", priority=True)
            # One free slot, but a priority host is already waiting: a
            # non-priority host must not jump the queue.
            await observer.acquire_observer_connection_slot("b", priority=True)
            normal = asyncio.create_task(
                observer.acquire_observer_connection_slot("low", priority=False)
            )
            prio = asyncio.create_task(
                observer.acquire_observer_connection_slot("high", priority=True)
            )
            await asyncio.sleep(0.05)
            assert not normal.done()
            assert not prio.done()
            assert observer.get_connection_slot_snapshot()["active"] == 2

            await observer.release_observer_connection_slot()
            await asyncio.wait_for(prio, timeout=2)
            assert not normal.done()
            snap = observer.get_connection_slot_snapshot()
            assert snap["active"] == 2
            assert snap["waiting"] == 1

            # Hand the last slot to the remaining (non-priority) waiter.
            await observer.release_observer_connection_slot()
            await asyncio.wait_for(normal, timeout=2)
            assert observer.get_connection_slot_snapshot()["active"] == 2
        finally:
            _reset_slots()

    asyncio.run(run_test())


def test_slot_gate_releases_all_slots_to_zero(monkeypatch):
    _set_limit(monkeypatch, 3)

    async def run_test():
        _reset_slots()
        try:
            await observer.acquire_observer_connection_slot("a", priority=False)
            await observer.acquire_observer_connection_slot("b", priority=False)
            await observer.acquire_observer_connection_slot("c", priority=False)
            assert observer.get_connection_slot_snapshot()["active"] == 3

            await observer.release_observer_connection_slot()
            await observer.release_observer_connection_slot()
            await observer.release_observer_connection_slot()
            # Extra releases must not go negative.
            await observer.release_observer_connection_slot()
            assert observer.get_connection_slot_snapshot()["active"] == 0
        finally:
            _reset_slots()

    asyncio.run(run_test())
