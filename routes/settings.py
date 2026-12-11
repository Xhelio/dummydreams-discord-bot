"""Admin panel for bot toggles, channels, hosts, aliases and role tiers."""

import json
import os
import re
from datetime import datetime
from urllib.parse import quote_plus
import pytz
from flask import Blueprint, render_template_string, request, redirect

def _url_q(text: str) -> str:
    return quote_plus(str(text or ""))

from db import (
    get_setting,
    set_setting,
    get_bool_setting,
    get_json_list_setting,
    get_int_list_setting,
    get_announcement_channel_ids,
    get_all_hosts,
    get_host_aliases,
    add_host_alias,
    delete_host_alias,
    get_db_connection,
    add_role_tier,
    update_role_tier,
    delete_role_tier,
    get_role_tier,
    get_role_tiers,
    get_tier_settings,
    get_channel_display_name,
    set_host_priority,
    log_activity_event,
)
from verification import fetch_tiktok_display_name
from styles import BASE_CSS, NAV_HTML, AUTO_REFRESH_JS
from runtime_status import get_bot_instance

settings_bp = Blueprint("settings", __name__, url_prefix="/admin")

_verification_refresh_handler = None
_presence_refresh_handler = None
_tier_refresh_handler = None


def set_verification_refresh_handler(handler):
    global _verification_refresh_handler
    _verification_refresh_handler = handler


def set_presence_refresh_handler(handler):
    global _presence_refresh_handler
    _presence_refresh_handler = handler


def set_tier_refresh_handler(handler):
    """Called after tier criteria change so Discord roles can be reconciled."""
    global _tier_refresh_handler
    _tier_refresh_handler = handler


def _parse_id_list(raw: str) -> list:
    values = []
    for part in re.split(r"[\s,]+", raw or ""):
        part = part.strip()
        if part.isdigit():
            values.append(int(part))
    return list(dict.fromkeys(values))


def _id_list_text(key: str, legacy_key: str) -> str:
    """Render a multi-ID setting as one ID per line, falling back to the old single value."""
    values = get_int_list_setting(key)
    if not values:
        legacy = (get_setting(legacy_key, "") or "").strip()
        if legacy.isdigit():
            values = [int(legacy)]
    return "\n".join(str(x) for x in values)


def _checkbox(name: str) -> str:
    return "1" if request.form.get(name) else "0"


def _current_guilds() -> list:
    """The Discord servers the bot is currently in, with their IDs.

    Shown in the admin panel so the operator can copy a server ID into the
    allowed-servers whitelist without hunting for it in Discord settings.
    """
    try:
        bot = get_bot_instance()
    except Exception:
        bot = None
    if bot is None:
        return []
    guilds = []
    for g in list(getattr(bot, "guilds", []) or []):
        try:
            guilds.append({"id": int(g.id), "name": getattr(g, "name", "") or str(g.id)})
        except Exception:
            continue
    return guilds


@settings_bp.route("/settings", methods=["GET"])
def view_settings():
    master = get_bool_setting("master_enabled", True)
    debug_mode = get_bool_setting("debug_mode", False)
    feature_keys = [
        ("feature_announcements", "📣 Live Announcements", "Send and remove live notifications in the announcement channels."),
        ("feature_verification", "🔐 Verification Bot", "Allow members to verify their TikTok account."),
        ("feature_role_tiers", "🏅 Role Tiers", "Grant and update coin tier roles."),
        ("feature_leaderboard", "🏆 Leaderboard Updater", "Post and periodically update the leaderboard message."),
        ("feature_live_tracking", "🎁 Gift & Live Tracking", "Record gifts and live session activity."),
    ]
    features = [
        {
            "key": key,
            "label": label,
            "help": help_text,
            "stored": get_bool_setting(key, True),
            "effective": master and get_bool_setting(key, True),
        }
        for key, label, help_text in feature_keys
    ]

    setting_values = {
        "verified_role_ids": _id_list_text("verified_role_ids", "verified_role_id"),
        "admin_role_ids": _id_list_text("admin_role_ids", "admin_role_id"),
        "verification_channel_id": get_setting("verification_channel_id", "") or "",
        "announcement_channel_ids": "\n".join(str(x) for x in get_announcement_channel_ids()),
        "leaderboard_channel_id": get_setting("leaderboard_channel_id", "") or "",
        "daily_leaderboard_channel_id": get_setting("daily_leaderboard_channel_id", "") or "",
        "monthly_leaderboard_channel_id": get_setting("monthly_leaderboard_channel_id", "") or "",
        "allowed_channel_ids": "\n".join(str(x) for x in get_json_list_setting("allowed_channel_ids")),
        "allowed_channels_enabled": get_bool_setting("allowed_channels_enabled", False),
        "allowed_guild_ids": "\n".join(str(x) for x in get_json_list_setting("allowed_guild_ids")),
        "allowed_guilds_enabled": get_bool_setting("allowed_guilds_enabled", False),
        "coin_only_verification_enabled": get_bool_setting("coin_only_verification_enabled", False),
        "coin_only_min_coins": get_setting("coin_only_min_coins", "100") or "100",
        "verification_click_timeout_seconds": get_setting("verification_click_timeout_seconds", "45") or "45",
        "max_concurrent_observer_connections": get_setting("max_concurrent_observer_connections", "2") or "2",
    }
    tier_cfg = get_tier_settings()
    tier_cfg["announce_channel_id"] = get_setting("role_tier_announce_channel_id", "") or ""
    tier_cfg["last_reset"] = get_setting("role_tier_last_reset", "") or "-"

    hosts = get_all_hosts()
    aliases = get_host_aliases()
    tiers_reset = get_role_tiers("reset")
    tiers_permanent = get_role_tiers("permanent")
    saved = request.args.get("saved") == "1"
    flash_msg = request.args.get("msg", "").strip()
    current_guilds = _current_guilds()
    allowed_guild_id_set = set(
        int(x) for x in get_json_list_setting("allowed_guild_ids") if str(x).lstrip("-").isdigit()
    )
    signer_configured = bool((os.environ.get("SIGN_API_KEY") or os.environ.get("TIKTOK_SIGN_API_KEY") or "").strip())
    flash_type = request.args.get("msg_type", "success").strip() or "success"

    html = """
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Bot Settings</title>
        <style>BASE_CSS_PLACEHOLDER</style>
        <link rel="manifest" href="/manifest.webmanifest">
        <meta name="theme-color" content="#0284c7">
        <meta name="mobile-web-app-capable" content="yes">
        <meta name="apple-mobile-web-app-capable" content="yes">
        <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
        <meta name="apple-mobile-web-app-title" content="DD Admin">
        <link rel="apple-touch-icon" href="/static/icons/apple-touch-icon.png">
        <script>
        if ('serviceWorker' in navigator) {
          window.addEventListener('load', function() {
            navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(function(){});
          });
        }
        </script>
    </head>
    <body>
        <div class="header">
            <h1>⚙️ Bot Settings</h1>
        </div>
        NAV_HTML_PLACEHOLDER

        {# Flash messages are rendered by NAV_HTML from ?msg= to avoid duplicates. #}

        <form id="bot-settings-form" action="/admin/settings/save" method="POST">
            <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
            <div class="card">
                <h2>🎛️ Feature Controls</h2>
                <div class="switch-row master-row">
                    <label class="switch-label" for="master_enabled">
                        <input type="checkbox" id="master_enabled" name="master_enabled" value="1" {% if master %}checked{% endif %}>
                        <span>Master Discord Bot</span>
                    </label>
                    <span class="switch-help">Turn the whole Discord bot on or off. Turning it off remembers every feature state below.</span>
                </div>
                <div class="switch-row">
                    <label class="switch-label" for="debug_mode">
                        <input type="checkbox" id="debug_mode" name="debug_mode" value="1" {% if debug_mode %}checked{% endif %}>
                        <span>🧪 Debug Mode</span>
                    </label>
                    <span class="switch-help">Show the current push/version code in the bot presence (admin toggle).</span>
                </div>
                <div id="feature-list">
                    {% for f in features %}
                    <div class="switch-row feature-row">
                        <label class="switch-label">
                            <input type="checkbox" name="{{ f.key }}" value="1"
                                   data-stored="{{ '1' if f.stored else '0' }}"
                                   {% if f.effective %}checked{% endif %}>
                            <span>{{ f.label }}</span>
                        </label>
                        <span class="switch-help">{{ f.help }}</span>
                    </div>
                    {% endfor %}
                </div>
            </div>

            <div class="card">
                <h2>🆔 Discord Channels &amp; Roles</h2>
                <p class="muted" style="margin:0 0 12px;">
                    These values are the <strong>global defaults</strong> for every server. Per-server
                    overrides are created by running the matching command inside that server
                    (<code>/set_verified_role</code>, <code>/verification setup</code>,
                    <code>/leaderboard</code> …); a server without its own override uses the values here.
                </p>
                <div class="form-grid two-col">
                    <div>
                        <label class="field-label">Verified Role IDs</label>
                        <textarea name="verified_role_ids" rows="2" placeholder="One role ID per line">{{ s.verified_role_ids }}</textarea>
                        <small class="field-help">One role ID per line. Every role listed is granted after verification.</small>
                    </div>
                    <div>
                        <label class="field-label">Admin Role IDs</label>
                        <textarea name="admin_role_ids" rows="2" placeholder="One role ID per line">{{ s.admin_role_ids }}</textarea>
                        <small class="field-help">One role ID per line. Members with any of these roles can use admin commands. If none of these roles exist in a server (e.g. a newly added one), the guild <strong>Administrator</strong> permission is used instead.</small>
                    </div>
                    <div>
                        <label class="field-label">Verification Channel ID</label>
                        <input type="text" name="verification_channel_id" value="{{ s.verification_channel_id }}" placeholder="Verification panel channel" inputmode="numeric">
                        <small class="field-help">When this ID changes, the old panel message is deleted and a new one is posted.</small>
                    </div>
                    <div>
                        <label class="field-label">All-Time Leaderboard Channel ID</label>
                        <input type="text" name="leaderboard_channel_id" value="{{ s.leaderboard_channel_id }}" placeholder="All-time leaderboard message channel" inputmode="numeric">
                        <small class="field-help">Tip: run <code>/leaderboard</code> in the target channel to set this automatically.</small>
                    </div>
                    <div>
                        <label class="field-label">Daily Leaderboard Channel ID</label>
                        <input type="text" name="daily_leaderboard_channel_id" value="{{ s.daily_leaderboard_channel_id }}" placeholder="Daily leaderboard message channel" inputmode="numeric">
                        <small class="field-help">Tip: run <code>/dailyleaderboard</code> in the target channel to set this automatically.</small>
                    </div>
                    <div>
                        <label class="field-label">Monthly Leaderboard Channel ID</label>
                        <input type="text" name="monthly_leaderboard_channel_id" value="{{ s.monthly_leaderboard_channel_id }}" placeholder="Monthly leaderboard message channel" inputmode="numeric">
                        <small class="field-help">Tip: run <code>/monthlyleaderboard</code> in the target channel to set this automatically.</small>
                    </div>
                    <div class="full-col">
                        <label class="field-label">Announcement Channel IDs</label>
                        <textarea name="announcement_channel_ids" rows="2" placeholder="One channel ID per line">{{ s.announcement_channel_ids }}</textarea>
                        <small class="field-help">One live message per target account in every channel listed. Removed channels are cleaned up automatically.</small>
                    </div>
                    <div class="full-col">
                        <label class="field-label">Allowed Bot Channel IDs</label>
                        <textarea name="allowed_channel_ids" rows="2" placeholder="One channel ID per line">{{ s.allowed_channel_ids }}</textarea>
                        <label class="inline-check">
                            <input type="checkbox" name="allowed_channels_enabled" value="1" {% if s.allowed_channels_enabled %}checked{% endif %}>
                            Restrict commands to these channels (off = every channel is allowed)
                        </label>
                    </div>
                </div>
            </div>

            <div class="card">
                <h2>🚪 Allowed Servers (Guild Whitelist)</h2>
                <p class="muted">List the Discord servers where the bot should accept commands.
                   When enabled, the bot is <strong>inactive in any server not listed here</strong>
                   (applies to admins too). When off, every server the bot is in is allowed.</p>
                <div class="form-grid two-col">
                    <div class="full-col">
                        <label class="field-label">Allowed Server IDs</label>
                        <textarea name="allowed_guild_ids" rows="2" placeholder="One server ID per line">{{ s.allowed_guild_ids }}</textarea>
                        <label class="inline-check">
                            <input type="checkbox" name="allowed_guilds_enabled" value="1" {% if s.allowed_guilds_enabled %}checked{% endif %}>
                            Only accept commands in the servers above (off = every server allowed)
                        </label>
                        <small class="field-help">⚠️ With it ON and an empty list, the bot will accept commands in no server.</small>
                    </div>
                </div>
                {% if current_guilds %}
                <div style="margin-top:14px;">
                    <label class="field-label" style="margin-top:0;">Servers the bot is currently in</label>
                    <div class="table-scroll">
                    <table>
                        <tr><th>Server</th><th>Server ID</th><th>Status</th></tr>
                        {% for g in current_guilds %}
                        <tr>
                            <td>{{ g.name }}</td>
                            <td><code>{{ g.id }}</code></td>
                            <td>
                                {% if not s.allowed_guilds_enabled %}
                                <span class="badge badge-inactive">whitelist off</span>
                                {% elif g.id in allowed_guild_id_set %}
                                <span class="badge badge-active">allowed</span>
                                {% else %}
                                <span class="badge" style="background:#b45309; color:#fef3c7;">not allowed</span>
                                {% endif %}
                            </td>
                        </tr>
                        {% endfor %}
                    </table>
                    </div>
                </div>
                {% endif %}
            </div>

            <div class="card">
                <h2>🔓 Coin-only Verification</h2>
                <div class="switch-row">
                    <label class="switch-label" for="coin_only_mode">
                        <input type="checkbox" id="coin_only_mode" name="coin_only_verification_enabled" value="1" {% if s.coin_only_verification_enabled %}checked{% endif %}>
                        <span>Grant the verified role from coins only</span>
                    </label>
                    <span class="switch-help">
                        Members claim a TikTok username with <strong>no ownership proof</strong>. If that
                        account already has at least the minimum coins, the link is created and the
                        verified + tier roles are granted immediately.
                    </span>
                </div>
                <div class="form-grid two-col" style="margin-top: 10px;">
                    <div>
                        <label class="field-label">Minimum coins for automatic grant</label>
                        <input type="number" name="coin_only_min_coins" min="0" step="1" value="{{ s.coin_only_min_coins }}" inputmode="numeric">
                        <small class="field-help">
                            Recommended: <strong>100</strong> (roughly one real supporter). Values below 50
                            make impersonation cheap. Use 0 only if you accept anybody claiming any account.
                        </small>
                    </div>
                    <div>
                        <span class="badge" style="background: {% if s.coin_only_verification_enabled %}#b45309{% else %}#475569{% endif %};">
                            {% if s.coin_only_verification_enabled %}Coin-only mode ON{% else %}Normal verification{% endif %}
                        </span>
                        <small class="field-help" style="display:block; margin-top:8px;">
                            ⚠️ Coin-only mode removes the ownership check. Anyone who knows a
                            supporter's TikTok name can claim it and steal their status. Keep the
                            threshold high and review the verification log regularly.
                        </small>
                    </div>
                </div>
                <div class="form-grid two-col" style="margin-top: 10px;">
                    <div>
                        <label class="field-label">Verification click timeout (seconds)</label>
                        <input type="number" name="verification_click_timeout_seconds" min="5" max="120" step="1" value="{{ s.verification_click_timeout_seconds }}" inputmode="numeric">
                        <small class="field-help">
                            How long <strong>Verify Bio</strong> and <strong>Verify via Live Greeting</strong> may
                            wait for TikTok or the database before the bot stops and shows a timeout message.
                            Default <strong>45</strong>, allowed 5–120.
                        </small>
                    </div>
                    <div>
                        <span class="badge" style="background:#334155;">Click timeout: {{ s.verification_click_timeout_seconds }}s</span>
                        <small class="field-help" style="display:block; margin-top:8px;">
                            ⏱️ A too-low value can cut off slow TikTok responses; a too-high value keeps
                            members waiting. 45 seconds is a safe default.
                        </small>
                    </div>
                </div>
            </div>

            <div class="card">
                <h2>🛰️ Live Tracking Slots</h2>
                <div class="form-grid two-col">
                    <div>
                        <label class="field-label">Max simultaneous connections</label>
                        <input type="number" name="max_concurrent_observer_connections" min="1" max="20" step="1" value="{{ s.max_concurrent_observer_connections }}" inputmode="numeric">
                        <small class="field-help">
                            Studio seats are limited: once this many accounts are connected at the
                            same time, other accounts <strong>wait instead of connecting</strong>. Priority
                            hosts are served first when a slot frees up. Default <strong>2</strong>.
                        </small>
                    </div>
                    <div>
                        <span class="badge" style="background:#334155;">Studio seats: {{ s.max_concurrent_observer_connections }}</span>
                        <small class="field-help" style="display:block; margin-top:8px;">
                            🛰️ Accounts that are live but not connected are still detected via probe
                            fallback, but gifts/chat are only tracked for connected accounts.
                        </small>
                    </div>
                </div>
            </div>

            <div class="card">
                <h2>🏅 Role Tier Settings</h2>
                <div class="form-grid two-col">
                    <div>
                        <label class="field-label">Tier Mode</label>
                        <select name="role_tiers_mode">
                            <option value="replace" {% if tier_cfg.mode == 'replace' %}selected{% endif %}>Replace (only the highest tier)</option>
                            <option value="stacked" {% if tier_cfg.mode == 'stacked' %}selected{% endif %}>Stacked (keep every earned tier)</option>
                        </select>
                    </div>
                    <div>
                        <label class="field-label">Tier-up Announcement Channel ID</label>
                        <input type="text" name="role_tier_announce_channel_id" value="{{ tier_cfg.announce_channel_id }}" placeholder="Tier up announcement channel" inputmode="numeric">
                    </div>
                    <div class="full-col">
                        <label class="inline-check">
                            <input type="checkbox" name="role_tiers_enabled" value="1" {% if tier_cfg.enabled %}checked{% endif %}>
                            Enable role tiers (reset group)
                        </label>
                        <label class="inline-check">
                            <input type="checkbox" name="role_tier_permanent_enabled" value="1" {% if tier_cfg.permanent_enabled %}checked{% endif %}>
                            Enable "all of the time" tiers (never reset)
                        </label>
                        <label class="inline-check">
                            <input type="checkbox" name="role_tier_reset_enabled" value="1" {% if tier_cfg.reset_enabled %}checked{% endif %}>
                            Enable scheduled reset for the reset group
                        </label>
                        <label class="inline-check">
                            <input type="checkbox" name="role_tier_announce" value="1" {% if tier_cfg.announce %}checked{% endif %}>
                            Announce tier upgrades
                        </label>
                    </div>
                    <div>
                        <label class="field-label">Reset Every</label>
                        <div class="inline-fields">
                            <input type="number" name="role_tier_reset_interval" min="1" value="{{ tier_cfg.reset_interval }}">
                            <select name="role_tier_reset_unit">
                                <option value="weeks" {% if tier_cfg.reset_unit == 'weeks' %}selected{% endif %}>Weeks</option>
                                <option value="months" {% if tier_cfg.reset_unit == 'months' %}selected{% endif %}>Months</option>
                            </select>
                        </div>
                        <small class="field-help">Last reset: {{ tier_cfg.last_reset }}</small>
                    </div>
                </div>
            </div>

            <div class="sticky-save-bar" id="settings-save-bar">
                <span class="save-state" role="status" aria-live="polite">
                    <span class="save-state-dot"></span>
                    <span id="settings-save-state-text">All changes saved</span>
                </span>
                <button type="submit" class="btn-save" id="settings-save-btn" disabled>💾 Save All Settings</button>
            </div>
        </form>

        <div class="card">
            <h2>🏅 Reset Tier List</h2>
            <p class="muted">Roles in this list are granted by coin amount and revoked by the scheduled reset. Edit Role ID and/or Minimum Coins and press Save — Discord roles are synced immediately.</p>
            <form action="/admin/settings/tier/add" method="POST" class="form-grid tier-form">
                <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                <input type="hidden" name="group_key" value="reset">
                <input type="text" name="role_id" value="" placeholder="Role ID" required autocomplete="off" inputmode="numeric">
                <input type="number" name="min_coins" value="" placeholder="Minimum coins" min="0" required autocomplete="off">
                <button type="submit">+ Add Reset Tier</button>
            </form>
            <div class="tier-list">
                {% for t in tiers_reset %}
                <div class="tier-row">
                    <div class="tier-meta">
                        <strong class="tier-name">{{ t.tier_name }}</strong>
                    </div>
                    <div class="tier-actions">
                        <form action="/admin/settings/tier/update/{{ t.id }}" method="POST" class="tier-coins-form">
                            <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                            <label class="tier-coins-field">
                                <span>Role ID</span>
                                <input type="text" name="role_id" value="{{ t.role_id }}" required autocomplete="off" inputmode="numeric">
                            </label>
                            <label class="tier-coins-field">
                                <span>Minimum coins</span>
                                <input type="number" name="min_coins" value="{{ t.min_coins }}" min="0" required
                                       inputmode="numeric">
                            </label>
                            <button type="submit" class="btn-action" style="background:#15803d;">Save</button>
                        </form>
                        <form action="/admin/settings/tier/delete/{{ t.id }}" method="POST" class="tier-delete-form" onsubmit="return confirm('Delete {{ t.tier_name }}?');">
                            <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                            <button type="submit" class="btn-action btn-del">Delete</button>
                        </form>
                    </div>
                </div>
                {% else %}
                <div class="empty-state">No reset tiers yet.</div>
                {% endfor %}
            </div>
        </div>

        <div class="card">
            <h2>♾️ All-the-Time Tier List</h2>
            <p class="muted">These roles use the same coin rules but are never removed by a reset. Edit Role ID and/or Minimum Coins and press Save — Discord roles are synced immediately.</p>
            <form action="/admin/settings/tier/add" method="POST" class="form-grid tier-form">
                <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                <input type="hidden" name="group_key" value="permanent">
                <input type="text" name="role_id" value="" placeholder="Role ID" required autocomplete="off" inputmode="numeric">
                <input type="number" name="min_coins" value="" placeholder="Minimum coins" min="0" required autocomplete="off">
                <button type="submit">+ Add All-the-Time Tier</button>
            </form>
            <div class="tier-list">
                {% for t in tiers_permanent %}
                <div class="tier-row">
                    <div class="tier-meta">
                        <strong class="tier-name">{{ t.tier_name }}</strong>
                    </div>
                    <div class="tier-actions">
                        <form action="/admin/settings/tier/update/{{ t.id }}" method="POST" class="tier-coins-form">
                            <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                            <label class="tier-coins-field">
                                <span>Role ID</span>
                                <input type="text" name="role_id" value="{{ t.role_id }}" required autocomplete="off" inputmode="numeric">
                            </label>
                            <label class="tier-coins-field">
                                <span>Minimum coins</span>
                                <input type="number" name="min_coins" value="{{ t.min_coins }}" min="0" required
                                       inputmode="numeric">
                            </label>
                            <button type="submit" class="btn-action" style="background:#15803d;">Save</button>
                        </form>
                        <form action="/admin/settings/tier/delete/{{ t.id }}" method="POST" class="tier-delete-form" onsubmit="return confirm('Delete {{ t.tier_name }}?');">
                            <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                            <button type="submit" class="btn-action btn-del">Delete</button>
                        </form>
                    </div>
                </div>
                {% else %}
                <div class="empty-state">No all-the-time tiers yet.</div>
                {% endfor %}
            </div>
        </div>

        <div class="card">
            <h2>🎯 Target Hosts & Connection Priority</h2>
            <div class="{{ 'notice-success' if signer_configured else 'notice-warning' }}">
                {% if signer_configured %}
                ✅ EulerStream sign API key detected (<code>SIGN_API_KEY</code>).
                {% else %}
                ⚠️ <strong>EulerStream API key missing.</strong>
                <span class="info-i" data-tip="Free tier limits daily connections per account, so websockets may fail and hosts may not be detected. Set SIGN_API_KEY (from eulerstream.com/pricing) on Render, then redeploy.">!</span>
                {% endif %}
            </div>
            <p class="muted" style="margin-top:8px;">Priority accounts use normal detection. Others follow the mode below. <span class="info-i" data-tip="Non-priority accounts can run slow or be disabled to reduce rate limits/load.">!</span></p>
            <form action="/admin/settings/host-priority-mode" method="POST" class="form-grid" style="grid-template-columns: 1fr 1fr auto; margin-bottom: 14px; align-items:end;">
                <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                <div>
                    <label for="non_priority_mode" class="muted" style="display:block; margin-bottom:4px;">Non-priority mode</label>
                    <select id="non_priority_mode" name="non_priority_mode">
                        <option value="slow" {% if non_priority_mode == 'slow' %}selected{% endif %}>Slow</option>
                        <option value="off" {% if non_priority_mode == 'off' %}selected{% endif %}>Off (no detect/connect)</option>
                    </select>
                </div>
                <div>
                    <label for="non_priority_slow_seconds" class="muted" style="display:block; margin-bottom:4px;">Slow interval (s)</label>
                    <input id="non_priority_slow_seconds" type="number" name="non_priority_slow_seconds" min="60" step="10" value="{{ non_priority_slow_seconds }}">
                </div>
                <button type="submit">Save Mode</button>
            </form>
            <form action="/admin/settings/host/add" method="POST" class="form-grid" style="grid-template-columns: 1fr auto; margin-bottom: 12px;">
                <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                <input type="text" name="tiktok_username" placeholder="TikTok username (@...) — channel name is fetched automatically" required>
                <button type="submit">+ Add Host</button>
            </form>
            <form action="/admin/settings/hosts/save" method="POST">
                <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                <div class="table-scroll">
                    <table>
                        <tr><th>ID</th><th>Username</th><th>Channel Name</th><th style="text-align:center;">Active</th><th style="text-align:center;">Priority</th><th>Delete</th></tr>
                        {% for h in hosts %}
                        <tr>
                            <td>{{ h[0] }}</td>
                            <td>@{{ h[1] }}</td>
                            <td>{{ h[2] }}</td>
                            <td style="text-align:center;">
                                <input type="checkbox" name="active_{{ h[0] }}" value="1" {% if h[3] %}checked{% endif %}>
                            </td>
                            <td style="text-align:center;">
                                <input type="checkbox" name="priority_{{ h[0] }}" value="1" {% if h[4] %}checked{% endif %}>
                            </td>
                            <td>
                                <label style="display:inline-flex; align-items:center; gap:6px; color:#fca5a5; font-size:0.85rem;">
                                    <input type="checkbox" name="delete_{{ h[0] }}" value="1"> Delete
                                </label>
                            </td>
                        </tr>
                        {% else %}
                        <tr><td colspan="6" class="muted">No hosts yet.</td></tr>
                        {% endfor %}
                    </table>
                </div>
                <div style="margin-top:12px; display:flex; gap:10px; align-items:center; flex-wrap:wrap;">
                    <button type="submit">Save Host Changes</button>
                    <span class="info-i" data-tip="Change multiple hosts (Active/Priority/Delete), then save once.">!</span>
                </div>
            </form>
            <p class="muted" style="margin-top:8px;">Non-priority: <strong>{{ 'slow (' ~ non_priority_slow_seconds ~ 's)' if non_priority_mode == 'slow' else 'off' }}</strong>.</p>
        </div>

        <div class="card">
            <h2>🏷️ Host Aliases</h2>
            <p class="muted">Case-insensitive names detected in live welcome messages and chat. Example: <code>mommy</code> → <strong>Sinta</strong>.</p>
            <form action="/admin/settings/alias/add" method="POST" class="form-grid alias-form">
                <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                <input type="text" name="alias" placeholder="Alias (e.g. mommy)" required>
                <input type="text" name="host_name" placeholder="Host name (e.g. Sinta)" required>
                <button type="submit">+ Add Alias</button>
            </form>
            <div class="table-scroll">
                <table>
                    <tr><th>Alias</th><th>Detected Host</th><th>Action</th></tr>
                    {% for alias, host in aliases %}
                    <tr>
                        <td><code>{{ alias }}</code></td>
                        <td><strong>{{ host }}</strong></td>
                        <td>
                            <form action="/admin/settings/alias/delete" method="POST" class="inline-form" onsubmit="return confirm('Delete alias {{ alias }}?');">
                                <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                                <input type="hidden" name="alias" value="{{ alias }}">
                                <button type="submit" class="btn-action btn-del">Delete</button>
                            </form>
                        </td>
                    </tr>
                    {% else %}
                    <tr><td colspan="3" class="muted">No aliases configured.</td></tr>
                    {% endfor %}
                </table>
            </div>
        </div>

        <script>
            (function () {
                const master = document.getElementById('master_enabled');
                const rows = Array.from(document.querySelectorAll('.feature-row input[type="checkbox"]'));
                if (!master) return;
                function storeStates() {
                    rows.forEach(cb => cb.dataset.saved = cb.checked ? '1' : '0');
                }
                function applyMaster() {
                    rows.forEach(cb => {
                        cb.disabled = !master.checked;
                        if (master.checked) {
                            cb.checked = cb.dataset.saved === '1';
                        } else {
                            cb.checked = false;
                        }
                    });
                }
                rows.forEach(cb => { cb.dataset.saved = cb.dataset.stored; });
                applyMaster();
                master.addEventListener('change', function () {
                    if (!master.checked) {
                        storeStates();
                    }
                    applyMaster();
                });
            })();
        </script>
        <script>
            (function () {
                const form = document.getElementById('bot-settings-form');
                const bar = document.getElementById('settings-save-bar');
                const btn = document.getElementById('settings-save-btn');
                const stateText = document.getElementById('settings-save-state-text');
                if (!form || !bar || !btn || !stateText) return;

                function snapshot() {
                    const entries = [];
                    new FormData(form).forEach(function (value, key) {
                        entries.push(key + '=' + String(value));
                    });
                    entries.sort();
                    return entries.join('&');
                }

                const initial = snapshot();
                let dirty = false;
                let submitting = false;

                function setDirty(next) {
                    dirty = next;
                    bar.classList.toggle('is-dirty', dirty);
                    stateText.textContent = dirty ? 'Unsaved changes' : 'All changes saved';
                    btn.disabled = !dirty || submitting;
                }

                function refresh() {
                    if (submitting) return;
                    setDirty(snapshot() !== initial);
                }

                form.addEventListener('input', refresh);
                form.addEventListener('change', refresh);

                form.addEventListener('submit', function () {
                    submitting = true;
                    dirty = false;
                    bar.classList.remove('is-dirty');
                    stateText.textContent = 'Saving…';
                    btn.disabled = true;
                    btn.textContent = '⏳ Saving…';
                });

                window.addEventListener('beforeunload', function (event) {
                    if (!dirty || submitting) return;
                    event.preventDefault();
                    event.returnValue = '';
                });
            })();
        </script>
        AUTO_REFRESH_JS_PLACEHOLDER
    </body>
    </html>
    """.replace("BASE_CSS_PLACEHOLDER", BASE_CSS).replace("NAV_HTML_PLACEHOLDER", NAV_HTML).replace("AUTO_REFRESH_JS_PLACEHOLDER", AUTO_REFRESH_JS)

    non_priority_mode = str(get_setting("non_priority_mode", "slow") or "slow").lower()
    if non_priority_mode not in ("slow", "off"):
        non_priority_mode = "slow"
    try:
        non_priority_slow_seconds = max(60, int(get_setting("non_priority_slow_seconds", "300") or 300))
    except Exception:
        non_priority_slow_seconds = 300

    return render_template_string(
        html,
        master=master,
        debug_mode=debug_mode,
        features=features,
        s=setting_values,
        tier_cfg=tier_cfg,
        hosts=hosts,
        aliases=aliases,
        tiers_reset=tiers_reset,
        tiers_permanent=tiers_permanent,
        saved=saved,
        flash_msg=flash_msg,
        signer_configured=signer_configured,
        flash_type=flash_type,
        non_priority_mode=non_priority_mode,
        non_priority_slow_seconds=non_priority_slow_seconds,
        current_guilds=current_guilds,
        allowed_guild_id_set=allowed_guild_id_set,
    )


@settings_bp.route("/settings/save", methods=["POST"])
def save_settings():
    master = _checkbox("master_enabled")
    old_debug_mode = get_bool_setting("debug_mode", False)
    set_setting("master_enabled", master)
    set_setting("debug_mode", _checkbox("debug_mode"))

    # Only overwrite feature flags while the master switch is on. While it is
    # off the UI shows every feature as off but their previous state is kept
    # so turning the master switch back on restores them.
    if master == "1":
        for key in (
            "feature_announcements",
            "feature_verification",
            "feature_role_tiers",
            "feature_leaderboard",
            "feature_live_tracking",
        ):
            set_setting(key, _checkbox(key))

    old_verification_channel = get_setting("verification_channel_id", "") or ""
    new_verification_channel = request.form.get("verification_channel_id", "").strip()
    for key in (
        "leaderboard_channel_id",
        "daily_leaderboard_channel_id",
        "monthly_leaderboard_channel_id",
        "role_tier_announce_channel_id",
    ):
        set_setting(key, request.form.get(key, "").strip())

    # Accept the old single-ID field too, in case a cached page is submitted.
    verified_raw = request.form.get("verified_role_ids")
    if verified_raw is None:
        verified_raw = request.form.get("verified_role_id", "")
    admin_raw = request.form.get("admin_role_ids")
    if admin_raw is None:
        admin_raw = request.form.get("admin_role_id", "")
    verified_role_ids = _parse_id_list(verified_raw)
    admin_role_ids = _parse_id_list(admin_raw)
    set_setting("verified_role_ids", json.dumps(verified_role_ids))
    set_setting("admin_role_ids", json.dumps(admin_role_ids))
    # Keep the legacy single-ID keys in sync so older code paths and rollbacks
    # still see the first configured role.
    set_setting("verified_role_id", str(verified_role_ids[0]) if verified_role_ids else "")
    set_setting("admin_role_id", str(admin_role_ids[0]) if admin_role_ids else "")

    set_setting("verification_channel_id", new_verification_channel)
    set_setting("allowed_channels_enabled", _checkbox("allowed_channels_enabled"))
    set_setting(
        "allowed_channel_ids",
        json.dumps(_parse_id_list(request.form.get("allowed_channel_ids", "")))
    )
    set_setting("allowed_guilds_enabled", _checkbox("allowed_guilds_enabled"))
    set_setting(
        "allowed_guild_ids",
        json.dumps(_parse_id_list(request.form.get("allowed_guild_ids", "")))
    )
    set_setting(
        "announcement_channel_ids",
        json.dumps(_parse_id_list(request.form.get("announcement_channel_ids", "")))
    )

    new_coin_only = _checkbox("coin_only_verification_enabled")
    set_setting("coin_only_verification_enabled", new_coin_only)
    try:
        min_coins = max(0, int(request.form.get("coin_only_min_coins", "100")))
    except (TypeError, ValueError):
        min_coins = 100
    set_setting("coin_only_min_coins", str(min_coins))
    try:
        click_timeout = int(request.form.get("verification_click_timeout_seconds", "45"))
    except (TypeError, ValueError):
        click_timeout = 45
    click_timeout = max(5, min(click_timeout, 120))
    set_setting("verification_click_timeout_seconds", str(click_timeout))

    try:
        max_slots = int(float(request.form.get("max_concurrent_observer_connections", "2")))
    except (TypeError, ValueError):
        max_slots = 2
    max_slots = max(1, min(max_slots, 20))
    set_setting("max_concurrent_observer_connections", str(max_slots))

    set_setting("role_tiers_mode", request.form.get("role_tiers_mode", "replace"))
    old_reset_enabled = get_bool_setting("role_tier_reset_enabled", False)
    old_interval = get_setting("role_tier_reset_interval", "4")
    old_unit = get_setting("role_tier_reset_unit", "weeks")
    set_setting("role_tiers_enabled", _checkbox("role_tiers_enabled"))
    set_setting("role_tier_permanent_enabled", _checkbox("role_tier_permanent_enabled"))
    set_setting("role_tier_reset_enabled", _checkbox("role_tier_reset_enabled"))
    set_setting("role_tier_announce", _checkbox("role_tier_announce"))
    try:
        interval = max(1, int(request.form.get("role_tier_reset_interval", "4")))
    except ValueError:
        interval = 4
    set_setting("role_tier_reset_interval", str(interval))
    unit = request.form.get("role_tier_reset_unit", "weeks")
    set_setting("role_tier_reset_unit", unit)

    # Start a fresh reset cycle when the schedule is enabled or changed so the
    # bot does not reset roles immediately after a long disabled period.
    reset_now_enabled = _checkbox("role_tier_reset_enabled") == "1"
    if reset_now_enabled and (
        not old_reset_enabled
        or str(old_interval) != str(interval)
        or old_unit != unit
    ):
        wib = pytz.timezone("Asia/Jakarta")
        set_setting("role_tier_last_reset", datetime.now(wib).strftime("%Y-%m-%d %H:%M:%S"))

    if new_verification_channel and new_verification_channel != old_verification_channel:
        if _verification_refresh_handler:
            try:
                _verification_refresh_handler(old_verification_channel, new_verification_channel)
            except Exception as e:
                print(f"[Settings] Verification panel refresh failed: {e}")

    if get_bool_setting("debug_mode", False) != old_debug_mode and _presence_refresh_handler:
        try:
            _presence_refresh_handler()
        except Exception as e:
            print(f"[Settings] Presence refresh failed: {e}")

    return redirect("/admin/settings?msg=" + _url_q("Settings saved.") + "&msg_type=success")


@settings_bp.route("/settings/tier/add", methods=["POST"])
def add_tier():
    group_key = request.form.get("group_key", "reset")
    role_id = request.form.get("role_id", "").strip()
    try:
        min_coins = max(0, int(request.form.get("min_coins", "0")))
    except ValueError:
        min_coins = 0
    if role_id.isdigit():
        add_role_tier(group_key, role_id, min_coins)
        return redirect("/admin/settings?msg=" + _url_q("Tier added.") + "&msg_type=success")
    return redirect("/admin/settings?msg=" + _url_q("Invalid role ID.") + "&msg_type=warning")


@settings_bp.route("/settings/tier/update/<int:tier_id>", methods=["POST"])
def update_tier(tier_id):
    try:
        min_coins = max(0, int(request.form.get("min_coins", "0")))
    except (TypeError, ValueError):
        return redirect(
            "/admin/settings?msg=" + _url_q("Invalid minimum coins.") + "&msg_type=warning"
        )
    role_id = (request.form.get("role_id") or "").strip()
    tier_changes = {"min_coins": min_coins}
    if "role_id" in request.form and role_id.isdigit() and role_id != "0":
        tier_changes["role_id"] = role_id
    elif role_id:
        # A posted but invalid role ID must not silently keep the old one.
        return redirect(
            "/admin/settings?msg=" + _url_q("Invalid role ID.")
            + "&msg_type=warning"
        )
    if not update_role_tier(tier_id, **tier_changes):
        return redirect(
            "/admin/settings?msg=" + _url_q("Tier not found.")
            + "&msg_type=warning"
        )
    log_activity_event(
        "role_tier",
        f"Tier {tier_id} minimum coins changed to {min_coins}; reconciling Discord roles.",
        "",
    )
    # Reconcile immediately: add roles to members who now qualify and remove
    # roles from members who no longer do. Runs on the bot event loop.
    if _tier_refresh_handler:
        try:
            _tier_refresh_handler()
        except Exception as e:
            print(f"[Settings] Tier role refresh failed: {e}")
    return redirect(
        "/admin/settings?msg=" + _url_q("Tier updated; Discord roles are syncing.")
        + "&msg_type=success"
    )


@settings_bp.route("/settings/tier/delete/<int:tier_id>", methods=["POST"])
def remove_tier(tier_id):
    delete_role_tier(tier_id)
    return redirect("/admin/settings?msg=" + _url_q("Tier deleted.") + "&msg_type=success")


@settings_bp.route("/settings/host/add", methods=["POST"])
def add_target_host():
    username = request.form.get("tiktok_username", "").strip().lower().lstrip("@")
    if username:
        display_name = fetch_tiktok_display_name(username)
        if not display_name or display_name == username:
            display_name = get_channel_display_name(username) or username
        conn = get_db_connection()
        try:
            conn.execute("""
                INSERT INTO hosts (tiktok_username, display_name, is_active)
                VALUES (?, ?, 1)
                ON CONFLICT(tiktok_username) DO UPDATE SET display_name = excluded.display_name
            """, (username, display_name))
            conn.commit()
        finally:
            conn.close()
    return redirect("/admin/settings?msg=" + _url_q("Host added/updated.") + "&msg_type=success")


@settings_bp.route("/settings/host/delete/<int:host_id>", methods=["POST"])
def remove_target_host(host_id):
    conn = get_db_connection()
    try:
        conn.execute("DELETE FROM hosts WHERE host_id = ?", (host_id,))
        conn.commit()
    finally:
        conn.close()
    return redirect("/admin/settings")


@settings_bp.route("/settings/host-priority-mode", methods=["POST"])
def save_host_priority_mode():
    mode = (request.form.get("non_priority_mode", "slow") or "slow").strip().lower()
    if mode not in ("slow", "off"):
        mode = "slow"
    try:
        slow_seconds = max(60, int(request.form.get("non_priority_slow_seconds", "300") or 300))
    except Exception:
        slow_seconds = 300
    set_setting("non_priority_mode", mode)
    set_setting("non_priority_slow_seconds", str(slow_seconds))
    log_activity_event("system", f"Host priority mode updated: non-priority={mode}, slow_seconds={slow_seconds}.", "")
    return redirect("/admin/settings?msg=" + _url_q("Host priority mode saved.") + "&msg_type=success")


@settings_bp.route("/settings/hosts/save", methods=["POST"])
def save_hosts_batch():
    conn = get_db_connection()
    changed = 0
    deleted = 0
    try:
        rows = conn.execute("SELECT host_id, tiktok_username, COALESCE(is_active,1), COALESCE(is_priority,1) FROM hosts").fetchall()
        for host_id, username, is_active, is_priority in rows:
            hid = str(host_id)
            if request.form.get(f"delete_{hid}") == "1":
                conn.execute("DELETE FROM hosts WHERE host_id = ?", (host_id,))
                deleted += 1
                changed += 1
                continue
            new_active = 1 if request.form.get(f"active_{hid}") == "1" else 0
            new_priority = 1 if request.form.get(f"priority_{hid}") == "1" else 0
            if int(is_active or 0) != new_active or int(is_priority or 0) != new_priority:
                conn.execute(
                    "UPDATE hosts SET is_active = ?, is_priority = ? WHERE host_id = ?",
                    (new_active, new_priority, host_id),
                )
                changed += 1
        conn.commit()
    finally:
        conn.close()
    log_activity_event("system", f"Batch host settings saved (changed={changed}, deleted={deleted}).", "")
    return redirect("/admin/settings?msg=" + _url_q(f"Host changes saved (changed={changed}, deleted={deleted}).") + "&msg_type=success")


@settings_bp.route("/toggle-host-priority/<int:host_id>", methods=["POST"])
def toggle_host_priority_route(host_id):
    # Kept for backward compatibility; settings UI now uses batch save.
    conn = get_db_connection()
    try:
        row = conn.execute("SELECT tiktok_username, COALESCE(is_priority,1) FROM hosts WHERE host_id = ?", (host_id,)).fetchone()
        if row:
            new_val = 0 if int(row[1] or 0) == 1 else 1
            conn.execute("UPDATE hosts SET is_priority = ? WHERE host_id = ?", (new_val, host_id))
            conn.commit()
            state = "priority (normal)" if new_val == 1 else "non-priority"
            log_activity_event("system", f"Host @{(row[0] or '').lower()} set to {state}.", (row[0] or "").lower())
    finally:
        conn.close()
    return redirect("/admin/settings?msg=" + _url_q("Host priority updated.") + "&msg_type=success")


@settings_bp.route("/settings/alias/add", methods=["POST"])
def add_alias():
    add_host_alias(request.form.get("alias", ""), request.form.get("host_name", ""))
    return redirect("/admin/settings?msg=" + _url_q("Alias saved.") + "&msg_type=success")


@settings_bp.route("/settings/alias/delete", methods=["POST"])
def remove_alias():
    delete_host_alias(request.form.get("alias", ""))
    return redirect("/admin/settings?msg=" + _url_q("Alias deleted.") + "&msg_type=success")
