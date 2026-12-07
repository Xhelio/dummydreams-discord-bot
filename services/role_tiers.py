"""Role tier configuration and auto-assignment logic.

Extracted from ``main.py`` so the role-tier rules can be tested independently
of the Discord client.
"""

from __future__ import annotations

import asyncio
import time

import discord

from db import (
    get_all_user_coin_totals,
    get_discord_id_from_tiktok,
    get_role_tiers,
    get_setting,
    get_tier_settings,
    is_feature_enabled,
    tier_reset_due,
)
from runtime.bot_gateway import get_bot
from runtime.tasks import supervisor as background_tasks
from services.verification import get_verified_roles

__all__ = [
    "_ROLE_TIER_CONFIG_CACHE",
    "_ROLE_TIER_CONFIG_CACHE_TTL_SECONDS",
    "_ROLE_TIER_CONFIG_CACHE_LOCK",
    "_TIER_RECONCILE_LOCK",
    "_get_cached_role_tier_config",
    "auto_assign_role",
    "invalidate_role_tier_config_cache",
    "reconcile_tier_roles",
    "schedule_tier_role_reconcile",
    "reset_tier_roles",
    "tier_reset_loop",
]


_ROLE_TIER_CONFIG_CACHE = {"expires_at": 0.0, "tier_cfg": None, "tiers": {}}

_ROLE_TIER_CONFIG_CACHE_TTL_SECONDS = 15.0

_ROLE_TIER_CONFIG_CACHE_LOCK = asyncio.Lock()


async def _get_cached_role_tier_config():
    now = time.monotonic()
    if _ROLE_TIER_CONFIG_CACHE["expires_at"] > now and _ROLE_TIER_CONFIG_CACHE["tier_cfg"] is not None:
        return _ROLE_TIER_CONFIG_CACHE["tier_cfg"], _ROLE_TIER_CONFIG_CACHE["tiers"]

    async with _ROLE_TIER_CONFIG_CACHE_LOCK:
        if _ROLE_TIER_CONFIG_CACHE["expires_at"] > now and _ROLE_TIER_CONFIG_CACHE["tier_cfg"] is not None:
            return _ROLE_TIER_CONFIG_CACHE["tier_cfg"], _ROLE_TIER_CONFIG_CACHE["tiers"]

        tier_cfg = await asyncio.to_thread(get_tier_settings)
        if not tier_cfg:
            _ROLE_TIER_CONFIG_CACHE.update(
                expires_at=now + _ROLE_TIER_CONFIG_CACHE_TTL_SECONDS,
                tier_cfg=None,
                tiers={},
            )
            return None, {}

        tiers = {}
        for row in await asyncio.to_thread(get_role_tiers):
            role_id = int(row["role_id"])
            group = row["group_key"]
            tiers.setdefault(group, []).append(
                {
                    "id": row["id"],
                    "tier_name": row["tier_name"],
                    "role_id": role_id,
                    "min_coins": row["min_coins"],
                    "sort_order": row.get("sort_order", 0),
                }
            )
        for g in tiers:
            tiers[g].sort(key=lambda x: (x["sort_order"], x["min_coins"]))

        _ROLE_TIER_CONFIG_CACHE.update(
            expires_at=time.monotonic() + _ROLE_TIER_CONFIG_CACHE_TTL_SECONDS,
            tier_cfg=tier_cfg,
            tiers=tiers,
        )
        return tier_cfg, tiers


async def auto_assign_role(tiktok_user: str, total_coins: int, discord_id: str = None, announce: bool = True):
    """Assign coin-tier roles to a member based on their current total coins."""
    tier_cfg, tiers = await _get_cached_role_tier_config()
    if not tier_cfg or not tiers:
        return

    if discord_id is None:
        discord_id = await get_discord_id_from_tiktok(tiktok_user)
    if not discord_id:
        return

    if not tier_cfg["announce"] or not is_feature_enabled("role_tiers"):
        announce = False

    member = None
    for guild in get_bot().guilds:
        member = guild.get_member(int(discord_id))
        if member:
            break

    if not member:
        return

    verified_roles = get_verified_roles(member.guild)
    verified_role_ids = {r.id for r in verified_roles} if verified_roles else set()

    user_groups = set()
    if discord_id:
        from db import get_user_mapping
        mapping = await get_user_mapping(discord_id)
        if mapping:
            user_groups.add(mapping.get("group_key", "reset"))

    current_roles = {r.id for r in member.roles}
    all_configured_role_ids = set()
    for group_tiers in tiers.values():
        for t in group_tiers:
            all_configured_role_ids.add(t["role_id"])

    roles_to_remove = current_roles & (all_configured_role_ids - verified_role_ids)
    roles_to_add = set()

    for group, group_tiers in tiers.items():
        if group not in user_groups:
            continue
        eligible = [
            (t, member.guild.get_role(t["role_id"]))
            for t in group_tiers
            if int(total_coins or 0) >= t["min_coins"] and member.guild.get_role(t["role_id"])
        ]
        if not eligible:
            continue
        highest = max(eligible, key=lambda x: x[0]["min_coins"], default=None)
        if highest and highest[1]:
            rid = highest[1].id
            if rid not in current_roles:
                roles_to_add.add(rid)

    if roles_to_remove:
        try:
            await member.remove_roles(*roles_to_remove, reason="Coin tier update")
        except Exception as e:
            print(f"[Discord] Error removing previous tier roles: {e}")

    if roles_to_add:
        try:
            await member.add_roles(*roles_to_add, reason="Coin tier update")
        except Exception as e:
            print(f"[Discord] Error assigning tier roles: {e}")

    if announce and roles_to_add:
        best_tier, best_role = max(
            [(t, r) for t, r in eligible if r and r.id in roles_to_add],
            key=lambda x: x[0]["min_coins"],
        )
        try:
            await _announce_tier_up(member, best_tier, best_role)
        except Exception as e:
            print(f"[Discord] Error announcing tier up: {e}")


_TIER_RECONCILE_LOCK = asyncio.Lock()


def invalidate_role_tier_config_cache():
    _ROLE_TIER_CONFIG_CACHE.update(expires_at=0.0, tier_cfg=None, tiers={})


async def reconcile_tier_roles(reason: str = "scheduled") -> int:
    """Reconcile tier roles for all mapped users."""
    if not is_feature_enabled("role_tiers"):
        return 0

    async with _TIER_RECONCILE_LOCK:
        try:
            tier_cfg, tiers = await _get_cached_role_tier_config()
            if not tier_cfg or not tiers:
                return 0

            coin_totals = await asyncio.to_thread(get_all_user_coin_totals)
            if not coin_totals:
                return 0

            if not get_bot().is_ready():
                return 0

            synced = 0
            for discord_id, tiktok_user, total_coins in coin_totals:
                try:
                    await auto_assign_role(
                        tiktok_user,
                        int(total_coins or 0),
                        discord_id=discord_id,
                        announce=False,
                    )
                    synced += 1
                except Exception as e:
                    print(f"[RoleTier] Reconcile failed for @{tiktok_user}: {e}")

            return synced
        except Exception as e:
            print(f"[RoleTier] Reconcile error: {e}")
            return 0


def schedule_tier_role_reconcile():
    background_tasks.submit(reconcile_tier_roles("scheduled"))


async def reset_tier_roles():
    """Remove all tier roles from all members across all guilds."""
    if not is_feature_enabled("role_tiers"):
        return

    tier_cfg, tiers = await _get_cached_role_tier_config()
    if not tier_cfg or not tiers:
        return

    all_tier_role_ids = set()
    for group_tiers in tiers.values():
        for t in group_tiers:
            all_tier_role_ids.add(t["role_id"])

    if not all_tier_role_ids:
        return

    removed = 0
    for guild in get_bot().guilds:
        for member in guild.members:
            roles_to_remove = [r for r in member.roles if r.id in all_tier_role_ids]
            if roles_to_remove:
                try:
                    await member.remove_roles(*roles_to_remove, reason="Scheduled role tier reset")
                    removed += 1
                except Exception as e:
                    print(f"[Tier Reset] Failed for {member.display_name}: {e}")

    try:
        channel_id = get_setting("role_reset_announcement_channel", "") or ""
        if channel_id.strip().isdigit():
            channel = get_bot().get_channel(int(channel_id)) or await get_bot().fetch_channel(int(channel_id))
            if channel:
                await channel.send(embed=discord.Embed(
                    title="🔄 Role Tier Reset",
                    description=f"The scheduled tier reset has completed. Roles were removed from **{removed}** member(s).",
                    color=discord.Color.orange()
                ))
    except Exception as e:
        print(f"[Tier Reset] Could not announce reset: {e}")


async def _announce_tier_up(member: discord.Member, role: discord.Role, tiktok_user: str, total_coins: int, tier_cfg: dict = None):
    if tier_cfg is None:
        tier_cfg = await asyncio.to_thread(get_tier_settings)
    if not tier_cfg["announce"] or not is_feature_enabled("role_tiers"):
        return
    channel_id = str(tier_cfg.get("announce_channel_id") or "").strip()
    if not channel_id.isdigit():
        return
    try:
        channel = get_bot().get_channel(int(channel_id)) or await get_bot().fetch_channel(int(channel_id))
        if not channel:
            return
        embed = discord.Embed(
            title="🎉 Tier Up!",
            description=(
                f"{member.mention} just reached **{role.name}**!\n\n"
                f"🎵 TikTok account: **@{tiktok_user}**\n"
                f"💰 Total coins: **{total_coins:,} c**"
            ),
            color=discord.Color.gold()
        )
        await channel.send(embed=embed)
    except Exception as e:
        print(f"[Discord] Failed to announce tier up: {e}")


async def tier_reset_loop():
    await asyncio.sleep(30)
    while True:
        try:
            if tier_reset_due() and is_feature_enabled("role_tiers"):
                await reset_tier_roles()
        except Exception as e:
            print(f"[Tier Reset] Loop error: {e}")
        await asyncio.sleep(1800)
