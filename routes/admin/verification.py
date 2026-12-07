"""Verification administration and Discord role grant/revoke routes."""

from . import admin_bp
from .common import (
    AUTO_REFRESH_JS,
    BASE_CSS,
    NAV_HTML,
    bot_gateway,
    delete_verification_status,
    get_all_verification_status,
    get_db_connection,
    get_json_list_setting,
    get_setting,
    log_activity_event,
    quote_plus,
    record_verification_method,
    redirect,
    render_template_string,
    save_verification_status,
)

def _get_bot_instance():
    """Return the running Discord bot through the runtime seam."""
    return bot_gateway.get_bot()


async def _fetch_member_from_guilds(bot, discord_id: int):
    for guild in list(getattr(bot, "guilds", []) or []):
        try:
            member = await guild.fetch_member(discord_id)
            return member, guild
        except Exception:
            continue
    return None, None


def check_discord_verification(discord_id, use_api: bool = True) -> dict:
    """Cek apakah member Discord benar-benar punya role verifikasi.

    use_api=True  -> boleh fetch live ke Discord kalau member tidak ada di cache.
    use_api=False -> hanya baca cache bot (cepat, untuk render halaman).
    """
    info = {
        "discord_name": "",
        "discord_handle": "",
        "guild_name": "",
        "has_role": None,
        "role_name": "",
        "error": "",
    }
    try:
        did_str = str(discord_id).strip()
        if not did_str.isdigit():
            raise ValueError
        discord_id_int = int(did_str)  # Python int is exact (no float)
    except (TypeError, ValueError):
        info["error"] = "Invalid Discord ID."
        return info

    bot = _get_bot_instance()
    if bot is None or not getattr(bot, "is_ready", lambda: False)():
        info["error"] = "Bot Discord belum siap/berjalan."
        return info

    member = None
    guild = None
    for g in list(getattr(bot, "guilds", []) or []):
        m = g.get_member(discord_id_int)
        if m:
            member, guild = m, g
            break

    if member is None and use_api:
        try:
            member, guild = bot_gateway.submit(
                _fetch_member_from_guilds(bot, discord_id_int),
                timeout=10,
                bot=bot,
            )
        except Exception as e:
            info["error"] = f"Failed cek ke Discord: {e}"

    if member is None:
        # Tetap tampilkan nama Discord kalau user masih ada di cache bot.
        try:
            user = bot.get_user(discord_id_int)
        except Exception:
            user = None
        if user is not None:
            info["discord_name"] = getattr(user, "display_name", None) or getattr(user, "name", "") or ""
            info["discord_handle"] = str(user)
        if not info["error"]:
            info["error"] = (
                "Member not found di server (mungkin sudah keluar)."
                if use_api else "Not checked yet (member tidak ada di cache bot)."
            )
        return info

    info["discord_name"] = getattr(member, "display_name", None) or getattr(member, "name", "") or ""
    info["discord_handle"] = str(member)
    info["guild_name"] = getattr(guild, "name", "") or ""

    roles = []
    try:
        roles = bot_gateway.get_verified_roles(guild)
    except Exception as e:
        info["error"] = f"Failed membaca role verifikasi: {e}"
        return info

    if not roles:
        info["error"] = "Role verifikasi belum diatur di Bot Settings."
        return info

    info["role_name"] = ", ".join(getattr(r, "name", "") or str(r.id) for r in roles)
    info["has_role"] = any(role in member.roles for role in roles)

    # Cache Discord bisa basi setelah role diubah manual. Kalau hasil cache
    # mengatakan belum punya role, cek sekali lagi langsung ke Discord agar
    # status verifikasi tidak salah lapor.
    if info["has_role"] is False and use_api:
        try:
            fresh_member, fresh_guild = bot_gateway.submit(
                _fetch_member_from_guilds(bot, discord_id_int),
                timeout=10,
                bot=bot,
            )
            if fresh_member is not None and fresh_guild is not None:
                member, guild = fresh_member, fresh_guild
                info["discord_name"] = getattr(member, "display_name", None) or getattr(member, "name", "") or ""
                info["discord_handle"] = str(member)
                info["guild_name"] = getattr(guild, "name", "") or ""
                fresh_roles = []
                try:
                    fresh_roles = bot_gateway.get_verified_roles(guild)
                except Exception:
                    fresh_roles = []
                if fresh_roles:
                    roles = fresh_roles
                    info["role_name"] = ", ".join(
                        getattr(r, "name", "") or str(r.id) for r in roles
                    )
                info["has_role"] = any(role in member.roles for role in roles)
        except Exception as e:
            # Jangan gagalkan seluruh pengecekan hanya karena fetch ulang
            # timeout; hasil cache tetap dipakai.
            print(f"[Verification] Fresh member fetch failed for {discord_id_int}: {e}")
    return info


async def _grant_role_async(bot, discord_id: int) -> dict:
    """Beri role verifikasi ke member (dipanggil di event loop bot)."""
    result = {
        "status": "error",
        "discord_name": "",
        "discord_handle": "",
        "guild_name": "",
        "role_name": "",
        "error": "",
    }

    member = None
    guild = None
    for g in list(getattr(bot, "guilds", []) or []):
        m = g.get_member(discord_id)
        if m:
            member, guild = m, g
            break
    if member is None:
        member, guild = await _fetch_member_from_guilds(bot, discord_id)

    if member is None or guild is None:
        result["error"] = "Member not found di server (mungkin sudah keluar)."
        return result

    result["discord_name"] = getattr(member, "display_name", None) or getattr(member, "name", "") or ""
    result["discord_handle"] = str(member)
    result["guild_name"] = getattr(guild, "name", "") or ""

    try:
        roles = bot_gateway.get_verified_roles(guild)
    except Exception as e:
        result["error"] = f"Failed membaca role verifikasi: {e}"
        return result

    if not roles:
        result["error"] = "Role verifikasi belum diatur di Bot Settings."
        return result

    result["role_name"] = ", ".join(getattr(r, "name", "") or str(r.id) for r in roles)

    missing_roles = [role for role in roles if role not in member.roles]
    if not missing_roles:
        result["status"] = "already"
        return result

    me = guild.me
    if me is None:
        try:
            me = await guild.fetch_member(bot.user.id)
        except Exception as e:
            result["error"] = f"No bisa memeriksa role bot di server: {e}"
            return result

    blocked = [role for role in missing_roles if role >= me.top_role]
    if blocked:
        result["error"] = (
            f"Role bot ({me.top_role.name}) tidak lebih tinggi dari role verifikasi "
            f"({', '.join(role.name for role in blocked)}). "
            "Naikkan posisi role bot di Server Settings > Roles."
        )
        return result
    if not me.guild_permissions.manage_roles:
        result["error"] = (
            "Bot tidak punya izin Manage Roles. Berikan izin itu ke bot di Server Settings > Roles."
        )
        return result

    try:
        await member.add_roles(*missing_roles, reason="Verification panel: grant verified role")
    except Exception as e:
        result["error"] = f"Discord menolak pemberian role: {e}"
        return result

    result["status"] = "granted"
    return result


def grant_verified_role(discord_id) -> dict:
    """Wrapper sinkron untuk route Flask: jalankan pemberian role di event loop bot."""
    try:
        did_str = str(discord_id).strip()
        if not did_str.isdigit():
            raise ValueError("not digits")
        did_int = int(did_str)  # safe in Python; never via float
    except (TypeError, ValueError):
        return {"status": "error", "error": "Invalid Discord ID."}

    bot = _get_bot_instance()
    if not bot_gateway.is_ready(bot):
        return {"status": "error", "error": "Bot Discord belum siap/berjalan."}

    try:
        result = bot_gateway.submit(
            _grant_role_async(bot, did_int), timeout=20, bot=bot
        )
        result["discord_id"] = did_str
        return result
    except TimeoutError:
        return {"status": "error", "error": "Discord did not respond within 20 seconds. Try again.", "discord_id": did_str}
    except Exception as e:
        return {"status": "error", "error": f"Failed to grant role: {e}", "discord_id": did_str}


def revoke_verification_roles(discord_id) -> dict:
    """Sync wrapper for Flask routes: strip verified + tier roles on the bot loop."""
    try:
        did_str = str(discord_id).strip()
        if not did_str.isdigit():
            raise ValueError("not digits")
        did_int = int(did_str)
    except (TypeError, ValueError):
        return {"ok": False, "detail": "Invalid Discord ID."}

    bot = _get_bot_instance()
    if not bot_gateway.is_ready(bot):
        return {"ok": False, "detail": "Discord bot is not running."}

    try:
        ok, detail = bot_gateway.revoke_verification_roles(
            did_int, timeout=20, bot=bot
        )
        return {"ok": bool(ok), "detail": detail}
    except TimeoutError:
        return {"ok": False, "detail": "Discord did not respond within 20 seconds."}
    except Exception as e:
        return {"ok": False, "detail": f"Revoke failed: {e}"}


def _save_grant_result(discord_id, result: dict, record_method: bool = False):
    """Save status verifikasi berdasarkan hasil pemberian role."""
    discord_id = str(discord_id).strip()
    status = result.get("status")
    info = {
        "discord_name": result.get("discord_name", ""),
        "discord_handle": result.get("discord_handle", ""),
        "guild_name": result.get("guild_name", ""),
        "has_role": True if status in ("granted", "already") else None,
        "role_name": result.get("role_name", ""),
        "error": result.get("error", "") if status == "error" else "",
    }
    try:
        save_verification_status(discord_id, **info)
    except Exception as e:
        print(f"[Verification] Failed to save grant status for {discord_id}: {e}")
    if record_method and status == "granted":
        try:
            record_verification_method(discord_id, "manual", "granted from the admin panel")
        except Exception as e:
            print(f"[Verification] Failed to record manual method for {discord_id}: {e}")
    return info



@admin_bp.route('/verifications', methods=['GET'])
def view_verifications():
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        
        users = cur.execute("""
            SELECT u.discord_id, u.tiktok_user, COALESCE(g.total_coins, 0), g.display_name
            FROM user_mappings u
            LEFT JOIN tiktok_gifts g ON LOWER(u.tiktok_user) = LOWER(g.tiktok_user)
            ORDER BY g.total_coins DESC
        """).fetchall()

        pending = cur.execute("""
            SELECT discord_id, tiktok_user, code, method, created_at, expires_at 
            FROM pending_verifications 
            ORDER BY created_at DESC
        """).fetchall()

        conn.close()
    except Exception as e:
        return f"<h3>Database Error: {e}</h3>", 500

    # Auto-fill rows never checked, from bot cache only (no API).
    # Normalize Discord IDs to strings for consistent display/lookup.
    users = [(str(u[0]).strip(),) + tuple(u[1:]) for u in users]
    pending = [(str(p[0]).strip(),) + tuple(p[1:]) for p in pending]

    statuses = get_all_verification_status()
    if any(u[0] not in statuses for u in users):
        bot = _get_bot_instance()
        if bot is not None and getattr(bot, "is_ready", lambda: False)():
            for u in users:
                if u[0] in statuses:
                    continue
                info = check_discord_verification(u[0], use_api=False)
                if info.get("discord_name") or info.get("error"):
                    save_verification_status(u[0], **info)
        statuses = get_all_verification_status()

    verified_role_ids = get_json_list_setting("verified_role_ids")
    if not verified_role_ids:
        legacy_verified_role = (get_setting("verified_role_id", "") or "").strip()
        if legacy_verified_role:
            verified_role_ids = [legacy_verified_role]
    verified_role_id = ", ".join(str(x) for x in verified_role_ids) if verified_role_ids else ""
    verification_channel_id = get_setting("verification_channel_id", "")

    html = """
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Manage TikTok Account Verification</title>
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
            <h1>🔐 Verification</h1>
        </div>
        NAV_HTML_PLACEHOLDER

        <div class="card">
            <h2>⚙️ Config</h2>
            <span class="info-i" data-tip="Verified role and verification channel are managed in Bot Settings, so all bot controls stay in one place.">!</span>
            <div class="table-scroll">
            <table>
                <tr><th>Setting</th><th>Value</th></tr>
                <tr><td>Verified Role IDs</td><td><code>{{ verified_role_id or '-' }}</code></td></tr>
                <tr><td>Verification Channel ID</td><td><code>{{ verification_channel_id or '-' }}</code></td></tr>
            </table>
            </div>
            <p style="margin-top: 12px;">
                <a href="/admin/settings" class="nav-btn" style="display:inline-flex;">⚙️ Open Bot Settings</a>
            </p>
        </div>

        <div class="card">
            <h2>✅ Verified Accounts (Discord &lt;-&gt; TikTok)</h2>
            <p style="color: #94a3b8; font-size: 0.85rem; margin-bottom: 12px;">
                Linked Discord ↔ TikTok accounts (one Discord per TikTok).
                <span class="info-i" data-tip="Role Status checks Discord directly. Method shows how the role was obtained, Note holds the detail (coins, bio code, live message), and Verified At is when the role was granted.">!</span>
            </p>
            <form action="/admin/reverify-all" method="POST" onsubmit="return confirm('Re-verify roles for all verified accounts?');" style="margin-bottom: 12px; display:inline-block; margin-right:8px;">
                <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                <button type="submit" class="btn-save" style="background:#0e7490;">🔁 Re-verify All</button>
            </form>
            <form action="/admin/grant-role-all" method="POST" onsubmit="return confirm('Grant the verified role to all verified accounts that are missing it?');" style="margin-bottom: 12px; display:inline-block;">
                <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                <button type="submit" class="btn-save" style="background:#15803d;">🛡️ Grant Role to All</button>
            </form>
            <div class="table-scroll">
            <table>
                {% set method_labels = {'coin_only':'💰 Coin-only','bio':'📝 Bio','live_code':'🔴 Live Code','live_greeting':'💬 Live Greeting','manual':'🛡️ Manual'} %}
                <tr>
                    <th>Discord ID</th>
                    <th>Discord Name</th>
                    <th>TikTok Username</th>
                    <th>Display Name</th>
                    <th>Total Coins</th>
                    <th>Method</th>
                    <th>Note</th>
                    <th>Verified At</th>
                    <th>Role Status</th>
                    <th>Action</th>
                </tr>
                {% for u in users %}
                {% set st = statuses.get(u[0]) %}
                <tr>
                    <td><code>{{ u[0] }}</code></td>
                    <td>
                        {% if st and st[1] %}
                        <strong>{{ st[1] }}</strong><br>
                        <span class="muted" style="font-size: 0.78rem;">{{ st[2] }}{% if st[3] %} · {{ st[3] }}{% endif %}</span>
                        {% else %}
                        <span class="muted">-</span>
                        {% endif %}
                    </td>
                    <td><strong>@{{ u[1] }}</strong></td>
                    <td>{{ u[3] or '-' }}</td>
                    <td><span class="badge">{{ u[2] }} c</span></td>
                    <td>
                        {% if st and st[8] %}
                        <span class="badge" style="background:#1d4ed8;">{{ method_labels.get(st[8], st[8]) }}</span>
                        {% else %}
                        <span class="muted">-</span>
                        {% endif %}
                    </td>
                    <td style="max-width: 260px;">
                        {% if st and st[9] %}
                        <span style="font-size: 0.8rem; word-break: break-word;">{{ st[9] }}</span>
                        {% else %}
                        <span class="muted">-</span>
                        {% endif %}
                    </td>
                    <td style="white-space: nowrap;">
                        {% if st and st[10] %}
                        <span style="font-size: 0.78rem;">{{ st[10] }} WIB</span>
                        {% else %}
                        <span class="muted">-</span>
                        {% endif %}
                    </td>
                    <td>
                        {% if not st %}
                        <span class="badge" style="background:#475569;">Not checked yet</span>
                        {% elif st[4] == 1 %}
                        <span class="badge" style="background:#15803d;">✅ Has role{% if st[5] %} ({{ st[5] }}){% endif %}</span>
                        {% elif st[4] == 0 %}
                        <span class="badge" style="background:#b91c1c;">❌ No role</span>
                        {% else %}
                        <span class="badge" style="background:#a16207;">⚠️ Could not check</span>
                        {% endif %}
                        {% if st and st[7] %}
                        <br><span class="muted" style="font-size: 0.75rem;">{{ st[7] }}</span>
                        {% endif %}
                        {% if st and st[6] %}
                        <br><span class="muted" style="font-size: 0.72rem;">checked: {{ st[6] }} WIB</span>
                        {% endif %}
                    </td>
                    <td>
                        <form action="/admin/reverify-user/{{ u[0] }}" method="POST" style="display:inline;">
                            <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                            <button type="submit" class="btn-action" style="background:#0e7490;">🔁 Re-verify</button>
                        </form>
                        <form action="/admin/grant-role/{{ u[0] }}" method="POST" style="display:inline;" onsubmit="return confirm('Grant the verified role to Discord ID {{ u[0] }}?');">
                            <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                            <button type="submit" class="btn-action" style="background:#15803d; margin-left: 6px;">🛡️ Grant Role</button>
                        </form>
                        <form action="/admin/revoke-role/{{ u[0] }}" method="POST" onsubmit="return confirm('Revoke the verified + tier roles for Discord ID {{ u[0] }}? The TikTok link is kept.');" style="display:inline; margin-left: 6px;">
                            <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                            <button type="submit" class="btn-action btn-del">🚫 Revoke Role</button>
                        </form>
                        <form action="/admin/unclaim-user/{{ u[0] }}" method="POST" onsubmit="return confirm('Remove the account link and revoke the verified + tier roles for Discord ID {{ u[0] }}?');" style="display:inline; margin-left: 6px;">
                            <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                            <button type="submit" class="btn-action btn-del">Unclaim</button>
                        </form>
                    </td>
                </tr>
                {% else %}
                <tr><td colspan="10" style="text-align:center; color:#64748b;">No verified accounts yet.</td></tr>
                {% endfor %}
            </table>
            </div>
        </div>

        <div class="card">
            <h2>⏳ Pending</h2>
            <table>
                <tr>
                    <th>Discord ID</th>
                    <th>TikTok Username</th>
                    <th>Verification Code</th>
                    <th>Method</th>
                    <th>Created At</th>
                    <th>Expires At (WIB)</th>
                </tr>
                {% for p in pending %}
                <tr>
                    <td><code>{{ p[0] }}</code></td>
                    <td><strong>@{{ p[1] }}</strong></td>
                    <td><span class="badge" style="background:#f59e0b; color:black;">{{ p[2] }}</span></td>
                    <td><span class="badge">{{ p[3]|upper }}</span></td>
                    <td>{{ p[4] }}</td>
                    <td>{{ p[5] }}</td>
                </tr>
                {% else %}
                <tr><td colspan="6" style="text-align:center; color:#64748b;">No pending verifications right now.</td></tr>
                {% endfor %}
            </table>
        </div>

        AUTO_REFRESH_JS_PLACEHOLDER
    </body>
    </html>
    """.replace("BASE_CSS_PLACEHOLDER", BASE_CSS).replace("NAV_HTML_PLACEHOLDER", NAV_HTML).replace("AUTO_REFRESH_JS_PLACEHOLDER", AUTO_REFRESH_JS)
    return render_template_string(html, users=users, pending=pending, verified_role_id=verified_role_id, verification_channel_id=verification_channel_id, statuses=statuses)

@admin_bp.route('/save-verification-settings', methods=['POST'])
def save_verification_settings():
    # Consolidated into /admin/settings to avoid duplicate/conflicting config.
    return redirect('/admin/settings')

@admin_bp.route('/reverify-user/<discord_id>', methods=['POST'])
def reverify_user(discord_id):
    discord_id = str(discord_id).strip()
    info = check_discord_verification(discord_id, use_api=True)
    save_verification_status(discord_id, **info)
    try:
        from db import log_activity_event
        log_activity_event(
            "system",
            f"Admin re-checked verification role for Discord ID {discord_id}: "
            f"has_role={info.get('has_role')} role={info.get('role_name') or '-'} "
            f"error={info.get('error') or '-'}.",
            discord_id,
        )
    except Exception:
        pass
    if info.get("has_role") is True:
        msg = f"✅ Member {info.get('discord_name') or discord_id} sudah punya role {info.get('role_name') or ''}.".strip()
        return redirect('/admin/verifications?msg=' + quote_plus(msg) + '&msg_type=success')
    if info.get("has_role") is False:
        msg = f"❌ Member {info.get('discord_name') or discord_id} BELUM punya role {info.get('role_name') or 'verifikasi'}. Link TikTok tetap ada, tapi role not found."
        return redirect('/admin/verifications?msg=' + quote_plus(msg) + '&msg_type=danger')
    msg = f"⚠️ No bisa mengecek {discord_id}: {info.get('error') or 'unknown error'}"
    return redirect('/admin/verifications?msg=' + quote_plus(msg) + '&msg_type=warning')

@admin_bp.route('/grant-role/<discord_id>', methods=['POST'])
def grant_role(discord_id):
    discord_id = str(discord_id).strip()
    result = grant_verified_role(discord_id)
    _save_grant_result(discord_id, result, record_method=True)
    name = result.get("discord_name") or discord_id
    role_name = result.get("role_name") or "verifikasi"
    status = result.get("status")
    try:
        from db import log_activity_event
        log_activity_event(
            "system",
            f"Admin grant verified role for Discord ID {discord_id}: status={status} "
            f"role={role_name} error={result.get('error') or '-'}.",
            discord_id,
        )
    except Exception:
        pass
    if status == "granted":
        msg = f"✅ Role {role_name} berhasil diberikan ke {name}."
        msg_type = "success"
    elif status == "already":
        msg = f"ℹ️ {name} sudah punya role {role_name}."
        msg_type = "success"
    else:
        msg = f"⚠️ Failed memberi role ke {name}: {result.get('error') or 'unknown error'}"
        msg_type = "danger"
    return redirect('/admin/verifications?msg=' + quote_plus(msg) + '&msg_type=' + msg_type)


@admin_bp.route('/grant-role-all', methods=['POST'])
def grant_role_all():
    try:
        conn = get_db_connection()
        rows = conn.execute("SELECT discord_id FROM user_mappings").fetchall()
        conn.close()
    except Exception as e:
        return redirect('/admin/verifications?msg=' + quote_plus(f'Failed to read verification data: {e}') + '&msg_type=danger')

    granted = 0
    already = 0
    failed = 0
    errors = []
    try:
        known_statuses = get_all_verification_status()
    except Exception:
        known_statuses = {}
    for (discord_id,) in rows:
        did = str(discord_id).strip()
        known = known_statuses.get(did)
        if known and len(known) > 4 and known[4] == 1:
            # Status last bilang sudah punya role; konfirmasi cepat dari
            # cache bot supaya akun yang role-nya dicabut tetap diperbaiki.
            cached = check_discord_verification(did, use_api=False)
            if cached.get("has_role") is True:
                already += 1
                continue
        result = grant_verified_role(did)
        _save_grant_result(did, result)
        status = result.get("status")
        if status == "granted":
            granted += 1
        elif status == "already":
            already += 1
        else:
            failed += 1
            if len(errors) < 3:
                name = result.get("discord_name") or did
                errors.append(f"{name}: {result.get('error') or 'unknown error'}")

    try:
        from db import log_activity_event
        log_activity_event(
            "system",
            f"Admin granted verified role to all accounts: total={len(rows)}, granted={granted}, "
            f"already={already}, failed={failed}.",
            "",
        )
    except Exception:
        pass

    msg = f"Grant roles complete: {granted} granted, {already} already had role, {failed} failed."
    if errors:
        msg += " Contoh gagal: " + " | ".join(errors)
    msg_type = "success" if failed == 0 else ("warning" if (granted or already) else "danger")
    return redirect('/admin/verifications?msg=' + quote_plus(msg) + '&msg_type=' + msg_type)


@admin_bp.route('/reverify-all', methods=['POST'])
def reverify_all():
    try:
        conn = get_db_connection()
        rows = conn.execute("SELECT discord_id FROM user_mappings").fetchall()
        conn.close()
    except Exception as e:
        return redirect('/admin/verifications?msg=' + quote_plus(f'Failed to read verification data: {e}') + '&msg_type=danger')

    total = 0
    ok = 0
    missing = 0
    unknown = 0
    for (discord_id,) in rows:
        did = str(discord_id).strip()
        info = check_discord_verification(did, use_api=True)
        save_verification_status(did, **info)
        total += 1
        if info.get("has_role") is True:
            ok += 1
        elif info.get("has_role") is False:
            missing += 1
        else:
            unknown += 1

    try:
        from db import log_activity_event
        log_activity_event(
            "system",
            f"Admin re-checked verification roles for all verified accounts: total={total}, has_role={ok}, missing={missing}, unchecked={unknown}.",
            "",
        )
    except Exception:
        pass

    msg = f"Re-verify complete: {total} checked, {ok} have role, {missing} missing role, {unknown} unknown."
    msg_type = "success" if missing == 0 and unknown == 0 else ("warning" if ok else "danger")
    return redirect('/admin/verifications?msg=' + quote_plus(msg) + '&msg_type=' + msg_type)

@admin_bp.route('/unclaim-user/<discord_id>', methods=['POST'])
def unclaim_user_admin(discord_id):
    discord_id = str(discord_id).strip()
    revoke = revoke_verification_roles(discord_id)

    conn = get_db_connection()
    try:
        conn.execute("DELETE FROM user_mappings WHERE discord_id = ?", (discord_id,))
        conn.commit()
    finally:
        conn.close()
    delete_verification_status(discord_id)

    try:
        log_activity_event(
            "verification",
            f"[Admin unclaim] Discord ID {discord_id} unlinked; roles: {revoke.get('detail', '')}",
            "",
        )
    except Exception:
        pass

    if revoke.get("ok"):
        msg = f"Unclaimed Discord ID {discord_id}. {revoke.get('detail', '')}".strip()
        msg_type = "success"
    else:
        msg = (
            f"Unclaimed Discord ID {discord_id}, but Discord roles were not revoked: "
            f"{revoke.get('detail', 'unknown error')}"
        )
        msg_type = "warning"
    return redirect('/admin/verifications?msg=' + quote_plus(msg) + '&msg_type=' + msg_type)

@admin_bp.route('/revoke-role/<discord_id>', methods=['POST'])
def revoke_role_admin(discord_id):
    """Remove the verified + tier roles but keep the TikTok link (an "unrole")."""
    discord_id = str(discord_id).strip()
    revoke = revoke_verification_roles(discord_id)

    if revoke.get("ok"):
        try:
            info = check_discord_verification(discord_id, use_api=False)
            info["has_role"] = False
            info["error"] = ""
            save_verification_status(discord_id, **info)
        except Exception as e:
            print(f"[Verification] Failed to save revoke status for {discord_id}: {e}")
        try:
            log_activity_event(
                "verification",
                f"[Admin revoke] Roles removed for Discord ID {discord_id}; roles: {revoke.get('detail', '')}",
                "",
            )
        except Exception:
            pass
        msg = f"Roles revoked for Discord ID {discord_id}. {revoke.get('detail', '')}".strip()
        msg_type = "success"
    else:
        msg = (
            f"Could not revoke roles for Discord ID {discord_id}: "
            f"{revoke.get('detail', 'unknown error')}"
        )
        msg_type = "warning"
    return redirect('/admin/verifications?msg=' + quote_plus(msg) + '&msg_type=' + msg_type)

