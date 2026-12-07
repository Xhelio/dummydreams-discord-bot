"""Contract tests for the Flask <-> Discord runtime seam."""

import asyncio
import threading
from types import SimpleNamespace

import pytest

from runtime import bot_gateway


def _running_loop():
    loop = asyncio.new_event_loop()
    started = threading.Event()

    def run():
        asyncio.set_event_loop(loop)
        loop.call_soon(started.set)
        loop.run_forever()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert started.wait(2.0), "bot loop did not start"
    return loop, thread


def _stop_loop(loop, thread):
    loop.call_soon_threadsafe(loop.stop)
    thread.join(2.0)
    loop.close()


def test_submit_runs_coroutine_on_bot_loop():
    loop, thread = _running_loop()
    try:
        bot = SimpleNamespace(loop=loop, is_ready=lambda: True)

        async def work():
            return 42

        assert bot_gateway.submit(work(), timeout=5, bot=bot) == 42
    finally:
        _stop_loop(loop, thread)


def test_submit_raises_when_loop_is_missing():
    async def work():
        return 1

    bot = SimpleNamespace(loop=None, is_ready=lambda: False)
    with pytest.raises(bot_gateway.BotUnavailable):
        bot_gateway.submit(work(), bot=bot)


def test_submit_soon_does_not_block_the_caller():
    loop, thread = _running_loop()
    done = threading.Event()
    try:
        bot = SimpleNamespace(loop=loop, is_ready=lambda: True)

        async def work():
            done.set()

        bot_gateway.submit_soon(work(), bot=bot)
        assert done.wait(2.0), "scheduled coroutine did not run"
    finally:
        _stop_loop(loop, thread)


def test_role_resolver_is_pluggable():
    bot_gateway.register_role_resolver(lambda guild: ["verified"])
    try:
        assert bot_gateway.get_verified_roles(object()) == ["verified"]
    finally:
        bot_gateway.register_role_resolver(None)
    assert bot_gateway.get_verified_roles(object()) == []


def test_revoke_requires_a_registered_handler():
    with pytest.raises(bot_gateway.BotUnavailable):
        bot_gateway.revoke_verification_roles(123, bot=SimpleNamespace(loop=None))
