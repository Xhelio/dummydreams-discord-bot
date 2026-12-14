import asyncio
import json
import os
from db import get_db_connection, get_current_host_for_account, get_channel_display_name

def get_schedule_info(tiktok_username: str, fresh_only: bool = False):
    """Mengembalikan nama host (berbasis welcome message) dan nama channel resmi.

    ``fresh_only`` ignores a host stored for a previous live when the current
    live has not confirmed it yet, so a periodic announcement refresh cannot
    reintroduce a stale host from the previous stream.
    """
    u_clean = tiktok_username.lower().lstrip("@")
    host_name = get_current_host_for_account(u_clean, fresh_only=fresh_only)
    account_name = get_channel_display_name(u_clean)
    return host_name, account_name

def load_role_config():
    if os.path.exists("config/roles.json"):
        try:
            with open("config/roles.json", "r") as f:
                data = json.load(f)
                return data.get("role_tiers", {}), data.get("stack_roles", False)
        except Exception:
            pass
    return {}, False

def load_summary_config():
    if os.path.exists("config/config.json"):
        try:
            with open("config/config.json", "r") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


async def get_schedule_info_async(tiktok_username: str, fresh_only: bool = False):
    """Run synchronous schedule/database lookups outside the asyncio event loop."""
    return await asyncio.to_thread(
        get_schedule_info, tiktok_username, fresh_only=fresh_only
    )
