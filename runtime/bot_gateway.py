"""Single seam between Flask worker threads and the Discord asyncio runtime.

Before this module existed, ``routes/admin.py`` reached into
``sys.modules["main"]`` to find the bot and called
``asyncio.run_coroutine_threadsafe(...).result(timeout=...)`` inline. That made
the web layer depend on the bot module's internals and duplicated the timeout
handling in several places.

Routes should use this module instead:

* :func:`get_bot` / :func:`is_ready` for read-only checks.
* :func:`submit` to run a coroutine on the bot loop and wait for its result.
* :func:`submit_soon` to schedule work without blocking the HTTP worker.
* :func:`get_verified_roles` and :func:`revoke_verification_roles` for the two
  bot-runtime helpers the admin panel needs.

The bot and the two helpers are registered by ``main.py`` at startup. Nothing
here imports ``main``, so there is no circular import and no second bot
instance can be created by the web layer.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Optional

import runtime_status

log = logging.getLogger("bot.gateway")

_role_resolver: Optional[Callable[[Any], list]] = None
_revoke_handler: Optional[Callable[[int], Any]] = None


class BotUnavailable(RuntimeError):
    """Raised when the Discord bot or its event loop is not available."""


def register_role_resolver(resolver: Optional[Callable[[Any], list]]) -> None:
    """Register ``main.get_verified_roles`` so routes never import ``main``."""
    global _role_resolver
    _role_resolver = resolver


def register_revoke_handler(handler: Optional[Callable[[int], Any]]) -> None:
    """Register the async revoke helper owned by the bot runtime."""
    global _revoke_handler
    _revoke_handler = handler


def get_bot():
    """Return the bot instance registered by ``main.py`` (or ``None``)."""
    return runtime_status.get_bot_instance()


def is_ready(bot=None) -> bool:
    """Return whether *bot* (default: the registered bot) is connected."""
    bot = bot if bot is not None else get_bot()
    if bot is None:
        return False
    try:
        return bool(bot.is_ready())
    except Exception:
        return False


def get_loop(bot=None):
    """Return the bot's running event loop, or ``None``."""
    bot = bot if bot is not None else get_bot()
    loop = getattr(bot, "loop", None) if bot is not None else None
    if loop is None or not loop.is_running():
        return None
    return loop


def submit(coro, *, timeout: float = 10.0, bot=None):
    """Run *coro* on the bot loop and block until it returns.

    Only call this from a non-asyncio thread (Flask/waitress workers). Raises
    :class:`BotUnavailable` when the loop is gone and ``TimeoutError`` when the
    bot does not answer in time.
    """
    loop = get_loop(bot)
    if loop is None:
        # Avoid "coroutine was never awaited" warnings when we cannot run it.
        close = getattr(coro, "close", None)
        if close is not None:
            close()
        raise BotUnavailable("Discord bot event loop is not running.")

    future = asyncio.run_coroutine_threadsafe(coro, loop)
    try:
        return future.result(timeout=timeout)
    except TimeoutError:
        future.cancel()
        raise


def submit_soon(coro, *, bot=None):
    """Schedule *coro* on the bot loop without waiting for it."""
    loop = get_loop(bot)
    if loop is None:
        close = getattr(coro, "close", None)
        if close is not None:
            close()
        raise BotUnavailable("Discord bot event loop is not running.")
    return asyncio.run_coroutine_threadsafe(coro, loop)


def get_verified_roles(guild) -> list:
    """Return the configured verified roles for *guild*.

    The implementation lives in the bot runtime; this function only exposes it
    through the seam. Returns an empty list when the resolver is not registered
    yet (for example during a cold test import).
    """
    if _role_resolver is None:
        return []
    return _role_resolver(guild)


def revoke_verification_roles(discord_id: int, *, timeout: float = 20.0, bot=None):
    """Run the bot runtime's async revoke helper and return ``(ok, detail)``."""
    if _revoke_handler is None:
        raise BotUnavailable("Revoke handler is not registered.")
    return submit(_revoke_handler(discord_id), timeout=timeout, bot=bot)
