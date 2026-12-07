"""Verification and onboarding helpers.

Extracted from ``main.py`` so the verification rules (role resolution,
coin-only configuration, the live-pending cache, and the embed copy) have one
home and can be tested without importing the Discord client.
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime

import discord
import pytz

from db import (
    get_bool_setting,
    get_guild_int_list,
    get_guild_setting,
    get_setting,
)

__all__ = [
    "SERVER_RULES",
    "_rules_fields",
    "build_server_rules_embed",
    "build_rules_welcome_embed",
    "build_verification_panel_embed",
    "get_verification_click_timeout",
    "build_verification_timeout_embed",
    "get_verified_roles",
    "get_verified_role",
    "MIN_COINS_FOR_STANDARD_VERIFICATION",
    "get_coin_only_verification_config",
    "build_coin_only_success_embed",
    "_LIVE_PENDING_CACHE",
    "_LIVE_PENDING_TTL",
    "_cache_live_pending",
    "_drop_live_pending",
    "_has_live_pending",
    "WELCOME_GREETINGS",
    "WELCOME_PHRASES",
    "is_welcome_message",
    "build_bio_verification_embed",
]


SERVER_RULES = (
    "**1. Be respectful.** Treat everyone with kindness. Harassment, hate speech, discrimination, bullying, or personal attacks are not allowed.",
    "**2. Keep it appropriate.** No NSFW, explicit, or disturbing content. Keep discussions and media suitable for the community.",
    "**3. No spam or self-promotion.** Avoid flooding chats, excessive mentions, repeated messages, or unsolicited advertising/links without permission.",
    "**4. Use the right channels.** Post content in the appropriate channels and follow any pinned guidelines or channel topics.",
    "**5. No cheating, scams, or malicious activity.** Do not share malware, phishing links, exploits, or attempt to deceive/scam members.",
    "**6. Protect privacy and safety.** Do not share personal information (yours or others’) or engage in doxxing.",
    "**7. Follow Discord’s Terms & Guidelines.** Comply with [Discord’s Terms of Service](https://discord.com/terms) and [Community Guidelines](https://discord.com/guidelines).",
    "**8. Listen to staff.** Moderators and admins may take action to maintain a safe environment. Contact staff respectfully if you need help.",
)


def _rules_fields() -> tuple[str, str]:
    """Split the shared rules into two balanced embed fields."""
    half = (len(SERVER_RULES) + 1) // 2
    return "\n".join(SERVER_RULES[:half]), "\n".join(SERVER_RULES[half:])


def build_server_rules_embed() -> discord.Embed:
    """Rules-only embed for the #rules channel."""
    embed = discord.Embed(
        title="📜 Server Rules",
        description=(
            "Please read and follow these rules to help keep this community safe, "
            "friendly, and enjoyable for everyone."
        ),
        color=discord.Color.blurple(),
    )
    rules_first, rules_second = _rules_fields()
    embed.add_field(name="Community Rules (1/2)", value=rules_first, inline=False)
    embed.add_field(name="Community Rules (2/2)", value=rules_second, inline=False)
    embed.add_field(
        name="Verification & Support",
        value=(
            "• **Verify your TikTok account** in the verification channel to unlock member access and roles.\n"
            "• **Need help?** Reach out to a moderator or admin respectfully."
        ),
        inline=False,
    )
    embed.set_footer(text="By participating in this server, you agree to follow these rules.")
    return embed


def build_rules_welcome_embed() -> discord.Embed:
    embed = discord.Embed(
        title="📜 Welcome to the Server!",
        description=(
            "Welcome! We’re glad to have you here.\n"
            "Please take a moment to read the rules below to help keep this community safe, friendly, and enjoyable for everyone."
        ),
        color=discord.Color.blurple(),
    )
    rules_first, rules_second = _rules_fields()
    embed.add_field(name="Server Rules (1/2)", value=rules_first, inline=False)
    embed.add_field(name="Server Rules (2/2)", value=rules_second, inline=False)
    embed.add_field(
        name="Getting Started",
        value=(
            "• **Read & follow the rules** to keep access to the server.\n"
            "• **Verify your account** (if required) in the designated verification channel to unlock full access/roles.\n"
            "• **Introduce yourself** and join the conversation in the appropriate channels.\n"
            "• If you need help, reach out to a moderator or admin."
        ),
        inline=False,
    )
    embed.set_footer(text="By participating in this server, you agree to follow these rules.")
    return embed


def build_verification_panel_embed() -> discord.Embed:
    embed = discord.Embed(
        title="🛡️ TIKTOK ACCOUNT VERIFICATION",
        description=(
            "Welcome to the server!\n\n"
            "To get your role and unlock access to every server channel, "
            "you must first **verify your TikTok account**.\n\n"
            "📌 **How to verify:**\n"
            "1. Click the **[ 🔑 Verify TikTok Account ]** button below.\n"
            "2. Enter your TikTok username in the form.\n"
            "3. Verification continues in your **Direct Messages** (so it won't disappear).\n"
            "4. Choose a verification method (**Live Greeting** or **Bio**).\n"
            "5. Once confirmed, your TikTok account is permanently linked and your server access role activates automatically!"
        ),
        color=discord.Color.from_rgb(0, 168, 255)
    )
    embed.set_footer(text="Dummy Dream Bot • Verification & Security System")
    return embed


def get_verification_click_timeout() -> float:
    """Seconds a verification click may spend on TikTok/DB work.

    Configurable in the admin panel (``verification_click_timeout_seconds``,
    default 45 s, clamped to 5-120 s). Kept well below Discord's 15-minute
    interaction-token lifetime so the user always gets a clear answer.
    """
    try:
        value = float(get_setting("verification_click_timeout_seconds", "45") or 45)
    except (TypeError, ValueError):
        value = 45.0
    return max(5.0, min(value, 120.0))


def build_verification_timeout_embed(action: str) -> discord.Embed:
    """Explain that a verification click hit its time limit."""
    seconds = int(get_verification_click_timeout())
    return discord.Embed(
        title="⏱️ Verification Timed Out",
        description=(
            f"The **{action}** check took longer than **{seconds} seconds**, "
            f"so the bot stopped waiting.\n\n"
            f"**What to do:**\n"
            f"1. Wait a few seconds, then click the button again.\n"
            f"2. Make sure your TikTok profile and bio are public.\n"
            f"3. If it keeps happening, try the other verification method or ask an admin.\n\n"
            f"⏱️ *The current limit is {seconds}s; admins can change it in the admin panel.*"
        ),
        color=discord.Color.orange(),
    )


def get_verified_roles(guild: discord.Guild) -> list:
    """Mengambil semua object Role verifikasi dari setting, env, roles.json, atau nama role."""
    if not guild:
        return []

    roles = []
    seen = set()

    def add(role):
        if role is not None and role.id not in seen:
            seen.add(role.id)
            roles.append(role)

    # 1. Cek dari bot_settings di database (per-server, fallback global, multi-ID)
    for role_id in get_guild_int_list(guild.id, "verified_role_ids"):
        add(guild.get_role(role_id))
    if not roles:
        role_id_str = get_guild_setting(guild.id, "verified_role_id", "") or ""
        if str(role_id_str).strip().isdigit():
            add(guild.get_role(int(str(role_id_str).strip())))
    # 2. Cek dari environment variable
    if not roles:
        env_id = os.environ.get("VERIFIED_ROLE_ID", "") or ""
        if env_id.strip().isdigit():
            add(guild.get_role(int(env_id.strip())))
    # 3. Cek dari config/roles.json
    if not roles:
        try:
            if os.path.exists("config/roles.json"):
                with open("config/roles.json", "r") as f:
                    data = json.load(f)
                    val = data.get("verified_role_id")
                    if val:
                        add(guild.get_role(int(val)))
        except Exception:
            pass
    # 4. Cari otomatis berdasarkan nama role standar
    if not roles:
        for r in guild.roles:
            if r.name.lower() in ["verified", "terverifikasi", "member"]:
                add(r)
                break
    return roles


def get_verified_role(guild: discord.Guild) -> discord.Role:
    """Backwards-compatible single role helper (returns the first configured role)."""
    roles = get_verified_roles(guild)
    return roles[0] if roles else None


MIN_COINS_FOR_STANDARD_VERIFICATION = 10


def get_coin_only_verification_config() -> dict:
    """Coin-only verification ("role murni"): grant access with no ownership proof.

    The claimed TikTok account only has to reach ``coin_only_min_coins`` total
    coins. Admins control it from Bot Settings.
    """
    try:
        enabled = get_bool_setting("coin_only_verification_enabled", False)
    except Exception:
        enabled = False
    try:
        min_coins = int(get_setting("coin_only_min_coins", "100") or 100)
    except (TypeError, ValueError):
        min_coins = 100
    if min_coins < 0:
        min_coins = 0
    return {"enabled": enabled, "min_coins": min_coins}


def build_coin_only_success_embed(tiktok_user: str, total_coins: int, min_coins: int,
                                  role_info: str) -> discord.Embed:
    """Confirmation embed for a coin-only (no proof) grant."""
    return discord.Embed(
        title="✅ Verification Complete (Coin-only)",
        description=(
            f"Your Discord account is now linked to TikTok **@{tiktok_user}**.\n\n"
            f"💰 Total coins: **{total_coins:,} c** "
            f"(minimum for automatic access: **{min_coins:,} c**)\n"
            f"🎭 Role: {role_info or 'granted'}\n\n"
            f"⚠️ This access was granted **without ownership proof** because the "
            f"account already reached the coin threshold. If this account is not "
            f"yours, contact an admin immediately — claiming someone else's account "
            f"can get your Discord account removed from the server."
        ),
        color=discord.Color.green()
    )


# In-memory guard: usernames that currently have a pending live verification.
# Without it every live-chat comment opened a Turso connection just to discover
# that nobody was verifying, which could starve the event loop.
_LIVE_PENDING_CACHE = {}  # tiktok username -> expiry epoch seconds


_LIVE_PENDING_TTL = 15 * 60


def _cache_live_pending(tiktok_user: str, expires_at: str = None):
    u = str(tiktok_user or "").lower().lstrip("@")
    if not u:
        return
    expires_epoch = time.time() + _LIVE_PENDING_TTL
    if expires_at:
        try:
            wib = pytz.timezone("Asia/Jakarta")
            expires_epoch = datetime.strptime(
                str(expires_at), "%Y-%m-%d %H:%M:%S"
            ).replace(tzinfo=wib).timestamp()
        except Exception:
            pass
    _LIVE_PENDING_CACHE[u] = expires_epoch


def _drop_live_pending(tiktok_user: str):
    _LIVE_PENDING_CACHE.pop(str(tiktok_user or "").lower().lstrip("@"), None)


def _has_live_pending(tiktok_user: str) -> bool:
    u = str(tiktok_user or "").lower().lstrip("@")
    expires = _LIVE_PENDING_CACHE.get(u)
    if not expires:
        return False
    if expires < time.time():
        _LIVE_PENDING_CACHE.pop(u, None)
        return False
    return True


WELCOME_GREETINGS = {
    "hi", "hii", "hiii", "hiiii", "hey", "heyy", "hello", "helo", "hallo",
    "yo", "greetings", "welcome",
}


WELCOME_PHRASES = (
    "good morning", "good afternoon", "good evening", "good night",
    "nice to meet you", "how are you",
)


def is_welcome_message(text: str) -> bool:
    """Return True when a live chat comment is an English welcome/greeting."""
    if not text:
        return False
    cleaned = re.sub(r"[^a-z\s]", " ", text.lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return False
    if cleaned.split(" ", 1)[0] in WELCOME_GREETINGS:
        return True
    return cleaned.startswith(WELCOME_PHRASES)


def build_bio_verification_embed(tiktok_user: str, code: str) -> discord.Embed:
    """Embed with the exact bio text the user must save before verifying."""
    return discord.Embed(
        title="📝 Verify via TikTok Bio",
        description=(
            f"TikTok account: **@{tiktok_user}**\n\n"
            f"🔑 **Set your TikTok bio to this verification text:**\n"
            f"```text\n{code}\n```\n"
            f"Use the **📋 Copy Code** button below to copy the code easily.\n\n"
            f"**Steps:**\n"
            f"1. Open the TikTok app.\n"
            f"2. Go to **Profile** -> **Edit profile** -> **Bio**.\n"
            f"3. Paste the verification text above into your bio and save it.\n"
            f"4. Click **[ 🔍 Verify Bio ]** below.\n\n"
            f"⏱️ *The code expires in 15 minutes. You can remove it from your bio after verification.*"
        ),
        color=discord.Color.gold()
    )
