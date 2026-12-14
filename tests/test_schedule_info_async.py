import asyncio
import threading

import utils


def test_get_schedule_info_async_offloads_blocking_lookup(monkeypatch):
    started = threading.Event()
    release = threading.Event()
    worker_thread_ids = []
    loop_thread_id = threading.get_ident()

    def blocking_lookup(username, fresh_only=False):
        worker_thread_ids.append(threading.get_ident())
        started.set()
        assert release.wait(timeout=2)
        return f"host:{username}", f"channel:{username}"

    monkeypatch.setattr(utils, "get_schedule_info", blocking_lookup)

    async def run_test():
        task = asyncio.create_task(utils.get_schedule_info_async("example"))
        try:
            assert await asyncio.to_thread(started.wait, 1)
            # The event loop remains responsive while the synchronous lookup waits.
            heartbeat = False
            await asyncio.sleep(0)
            heartbeat = True
            assert heartbeat
        finally:
            release.set()

        assert await task == ("host:example", "channel:example")
        assert worker_thread_ids
        assert worker_thread_ids[0] != loop_thread_id

    asyncio.run(run_test())


def test_get_schedule_info_forwards_fresh_only(monkeypatch):
    calls = []

    def fake_host_lookup(username, fresh_only=False):
        calls.append((username, fresh_only))
        return "Host" if fresh_only else "Biu"

    monkeypatch.setattr(utils, "get_current_host_for_account", fake_host_lookup)
    monkeypatch.setattr(utils, "get_channel_display_name", lambda username: "Jeremy Jean")

    assert utils.get_schedule_info("@ClarissaDreams") == ("Biu", "Jeremy Jean")
    assert utils.get_schedule_info("@ClarissaDreams", fresh_only=True) == (
        "Host",
        "Jeremy Jean",
    )
    assert calls == [("clarissadreams", False), ("clarissadreams", True)]


def test_get_schedule_info_async_forwards_fresh_only(monkeypatch):
    seen = {}

    async def run_test():
        def fake(username, fresh_only=True):
            seen["fresh_only"] = fresh_only
            seen["username"] = username
            return "Host", "Jeremy Jean"

        monkeypatch.setattr(utils, "get_schedule_info", fake)
        return await utils.get_schedule_info_async("clarissadreams", fresh_only=True)

    assert asyncio.run(run_test()) == ("Host", "Jeremy Jean")
    assert seen["fresh_only"] is True
