"""Leaderboard rendering, persistence, and background loop.

Extracted from ``main.py`` so the leaderboard logic can be tested without
a live Discord connection.
"""

from __future__ import annotations

import asyncio

import discord

from db import (
    get_db_connection,
    get_daily_top_supporters,
    get_guild_setting,
    get_guild_setting_exact,
    get_monthly_top_supporters,
    is_feature_enabled,
    queue_guild_setting,
    queue_setting,
    set_guild_setting,
    set_setting,
)
from runtime.bot_gateway import get_bot
import log_setup

__all__ = [
    "LEADERBOARD_ALLTIME",
    "LEADERBOARD_DAILY",
    "LEADERBOARD_MONTHLY",
    "_LEADERBOARD_CONFIG",
    "_LEADERBOARD_UPDATE_LOCK",
    "_LEADERBOARD_MARKER_PREFIX",
    "_leaderboard_marker",
    "_load_leaderboard_rows",
    "build_leaderboard_embed",
    "_persist_bot_setting",
    "_persist_guild_setting",
    "_resolve_leaderboard_channel",
    "_find_tracked_leaderboard_message",
    "update_leaderboard_message",
    "leaderboard_loop",
]


LEADERBOARD_ALLTIME = "alltime"


LEADERBOARD_DAILY = "daily"


LEADERBOARD_MONTHLY = "monthly"


_LEADERBOARD_CONFIG = {
    LEADERBOARD_ALLTIME: {
        "label": "All-time",
        "title": "🏆 All-Time Top Supporters",
        "value_label": "All-Time Coins",
        "channel_setting": "leaderboard_channel_id",
        "message_setting": "leaderboard_message_id",
        "message_channel_setting": "leaderboard_message_channel_id",
    },
    LEADERBOARD_DAILY: {
        "label": "Daily",
        "title": "🏆 Today's Coin Ranking",
        "value_label": "Today's Coins",
        "channel_setting": "daily_leaderboard_channel_id",
        "message_setting": "daily_leaderboard_message_id",
        "message_channel_setting": "daily_leaderboard_message_channel_id",
    },
    LEADERBOARD_MONTHLY: {
        "label": "Monthly",
        "title": "🏆 Monthly Top Supporters",
        "value_label": "This Month's Coins",
        "channel_setting": "monthly_leaderboard_channel_id",
        "message_setting": "monthly_leaderboard_message_id",
        "message_channel_setting": "monthly_leaderboard_message_channel_id",
    },
}


_LEADERBOARD_UPDATE_LOCK = asyncio.Lock()


_LEADERBOARD_MARKER_PREFIX = "board:"


def _leaderboard_marker(period: str) -> str:
    return f"{_LEADERBOARD_MARKER_PREFIX}{period}"


def _load_leaderboard_rows(period: str):
    if period == LEADERBOARD_ALLTIME:
        conn = get_db_connection()
        try:
            return conn.execute("""
                SELECT tiktok_user, display_name, total_coins
                FROM tiktok_gifts ORDER BY total_coins DESC LIMIT 10
            """).fetchall()
        finally:
            conn.close()
    if period == LEADERBOARD_DAILY:
        return get_daily_top_supporters()
    if period == LEADERBOARD_MONTHLY:
        return get_monthly_top_supporters()
    raise ValueError(f"Unknown leaderboard period: {period}")


def build_leaderboard_embed(title: str, rows, value_label: str = "Total Coins", marker: str = "") -> discord.Embed:
    embed = discord.Embed(
        title=title,
        color=discord.Color.gold(),
    )
    footer = f"Dummy Dream Bot • {value_label} • updated automatically"
    if marker:
        footer += f" • {marker}"
    embed.set_footer(text=footer)
    if not rows:
        embed.description = "No coin data recorded yet."
        return embed
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    lines = []
    for idx, row in enumerate(rows, start=1):
        username, display_name, coins = row[0], row[1], row[2]
        name = display_name or f"@{username}"
        prefix = medals.get(idx, f"`#{idx}`")
        lines.append(f"{prefix} **{name}** — `{int(coins or 0):,} c`")
    embed.description = "\n".join(lines)
    return embed


async def _persist_bot_setting(key: str, value: str) -> bool:
    """Persist a bot setting without blocking the event loop.

    ``queue_setting`` publishes the value to the cache immediately and writes
    in the background. If the queue is full, fall back to a thread write so a
    freshly sent message id is never silently dropped.
    """
    if queue_setting(key, value):
        return True
    try:
        await asyncio.to_thread(set_setting, key, value)
        return True
    except Exception as e:
        log_setup.get_logger(__name__).warning("[Settings] Could not persist %s: %s", key, e)
        return False


async def _persist_guild_setting(guild_id, key: str, value: str) -> bool:
    """Persist a guild-scoped setting without blocking the event loop."""
    if queue_guild_setting(guild_id, key, value):
        return True
    try:
        await asyncio.to_thread(set_guild_setting, guild_id, key, value)
        return True
    except Exception as e:
        log_setup.get_logger(__name__).warning("[Settings] Could not persist guild:%s %s: %s", guild_id, key, e)
        return False


async def _resolve_leaderboard_channel(channel_id: str):
    channel = get_bot().get_channel(int(channel_id))
    if channel:
        return channel
    try:
        return await get_bot().fetch_channel(int(channel_id))
    except Exception:
        return None


async def _find_tracked_leaderboard_message(channel, period: str):
    """Find an existing auto-updated leaderboard message when its id was lost.

    The footer marker makes this safe: manual command replies and unrelated bot
    messages do not carry it, so they are never adopted as the tracked message.
    """
    marker = _leaderboard_marker(period)
    found = None
    try:
        async for candidate in channel.history(limit=100):
            if not candidate.author or candidate.author.id != get_bot().user.id:
                continue
            if not candidate.embeds:
                continue
            footer = candidate.embeds[0].footer
            if not footer or marker not in (footer.text or ""):
                continue
            if found is None:
                # Newest matching message becomes the single tracked message.
                found = candidate
            else:
                # Best-effort cleanup of older duplicates left by an earlier
                # resend. Only bot-authored messages with this board's marker
                # are touched.
                try:
                    await candidate.delete()
                except Exception:
                    pass
    except Exception as e:
        log_setup.get_logger(__name__).debug("[Leaderboard:%s] Could not scan channel history: %s", period, e)
    return found


async def update_leaderboard_message(period: str = LEADERBOARD_ALLTIME, *, force: bool = False, guild_id=None) -> bool:
    """Refresh one leaderboard message. Returns True when posted or edited.

    The tracked message is always edited in place. A new message is only sent
    when no leaderboard message exists yet (first setup or an explicit channel
    move). Transient Discord errors never trigger a resend; the next cycle
    retries the edit instead.

    ``force`` bypasses the leaderboard feature toggle so an admin command can
    show the message immediately even while periodic updates are disabled.

    ``guild_id`` scopes the channel/message settings to one server; when None
    the global (default) leaderboard settings are used.
    """
    if not force and not is_feature_enabled("leaderboard"):
        return False

    # Serialize loop updates and admin commands so two refreshes can never both
    # decide to send a new message.
    async with _LEADERBOARD_UPDATE_LOCK:
        cfg = _LEADERBOARD_CONFIG[period]
        channel_id = str(get_guild_setting(guild_id, cfg["channel_setting"], "") or "").strip()
        if not channel_id.isdigit():
            return False
        channel = await _resolve_leaderboard_channel(channel_id)
        if channel is None:
            return False

        rows = await asyncio.to_thread(_load_leaderboard_rows, period)
        embed = build_leaderboard_embed(
            cfg["title"], rows, cfg["value_label"], marker=_leaderboard_marker(period)
        )

        message_id = str(get_guild_setting(guild_id, cfg["message_setting"], "") or "").strip()
        tracked_channel_id = str(get_guild_setting(guild_id, cfg["message_channel_setting"], "") or "").strip()

        if message_id and tracked_channel_id and tracked_channel_id != str(channel.id):
            # Explicit relocation (admin changed the channel): delete the old
            # message, then post once in the new channel. This is the only case
            # where the updater intentionally sends another message.
            try:
                old_channel = await _resolve_leaderboard_channel(tracked_channel_id)
                if old_channel is not None:
                    old_msg = await old_channel.fetch_message(int(message_id))
                    await old_msg.delete()
            except discord.NotFound:
                pass
            except Exception as e:
                log_setup.get_logger(__name__).warning(
                    "[Leaderboard:%s] Cannot delete old message %s in channel %s: %s",
                    period, message_id, tracked_channel_id, e,
                )
            message_id = ""
            await _persist_guild_setting(guild_id, cfg["message_setting"], "")
            await _persist_guild_setting(guild_id, cfg["message_channel_setting"], "")

        if message_id and (not tracked_channel_id or tracked_channel_id == str(channel.id)):
            try:
                tracked_msg = await channel.fetch_message(int(message_id))
            except discord.NotFound:
                # The tracked message no longer exists, so replacing it cannot
                # create a duplicate.
                message_id = ""
            except Exception as e:
                # Missing permissions, rate limit, network, 5xx... Keep the id
                # and retry next cycle instead of posting a duplicate.
                log_setup.get_logger(__name__).warning(
                    "[Leaderboard:%s] Cannot fetch tracked message %s; retrying later: %s",
                    period, message_id, e,
                )
                return False
            else:
                try:
                    await tracked_msg.edit(embed=embed)
                    await _persist_guild_setting(guild_id, cfg["message_channel_setting"], str(channel.id))
                    return True
                except discord.NotFound:
                    message_id = ""
                except Exception as e:
                    log_setup.get_logger(__name__).warning(
                        "[Leaderboard:%s] Cannot edit tracked message %s; retrying later: %s",
                        period, message_id, e,
                    )
                    return False

        if not message_id:
            # No tracked id (first setup, channel move, or deleted message).
            # Recover an existing auto-updated message before sending a new one
            # so a lost id never leaves a duplicate behind.
            existing = await _find_tracked_leaderboard_message(channel, period)
            if existing is not None:
                try:
                    await existing.edit(embed=embed)
                    await _persist_guild_setting(guild_id, cfg["message_setting"], str(existing.id))
                    await _persist_guild_setting(guild_id, cfg["message_channel_setting"], str(channel.id))
                    return True
                except Exception as e:
                    log_setup.get_logger(__name__).warning(
                        "[Leaderboard:%s] Cannot edit recovered message %s; retrying later: %s",
                        period, existing.id, e,
                    )
                    return False

        msg = await channel.send(embed=embed)
        await _persist_guild_setting(guild_id, cfg["message_setting"], str(msg.id))
        await _persist_guild_setting(guild_id, cfg["message_channel_setting"], str(channel.id))
        return True


async def leaderboard_loop():
    await asyncio.sleep(15)
    while True:
        for period, cfg in _LEADERBOARD_CONFIG.items():
            # Global (default) board first.
            try:
                await update_leaderboard_message(period)
            except Exception as e:
                print(f"[Leaderboard:{period}] Global update failed: {e}")
            # Per-server boards: only those that set their own channel.
            for guild in list(get_bot().guilds):
                has_own_channel = bool(get_guild_setting_exact(guild.id, cfg["channel_setting"]))
                if not has_own_channel:
                    continue
                try:
                    await update_leaderboard_message(period, guild_id=guild.id)
                except Exception as e:
                    print(f"[Leaderboard:{period}] Update failed for guild {guild.id}: {e}")
        await asyncio.sleep(180)
