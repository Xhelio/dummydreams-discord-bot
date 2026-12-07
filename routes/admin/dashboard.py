"""Admin dashboard, host/viewer, monitor, activity, and log routes."""

from . import admin_bp
from .common import (
    AUTO_REFRESH_JS,
    BASE_CSS,
    NAV_HTML,
    backfill_gift_logs_from_daily,
    datetime,
    fetch_tiktok_display_name,
    get_active_hosts,
    get_activity_logs,
    get_channel_display_name,
    get_coin_integrity,
    get_db_connection,
    get_live_snapshot,
    get_recent_gift_activities,
    log_activity_event,
    os,
    pytz,
    quote_plus,
    recalculate_coin_totals,
    redirect,
    render_template_string,
    request,
    sync_valid_hosts,
    test_gift_log_write,
)

@admin_bp.route('/data', methods=['GET'])
def view_data():
    integrity = get_coin_integrity()
    html = """
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Database Admin Panel</title>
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
            <h1>🛡️ Database Admin Panel</h1>
        </div>
        NAV_HTML_PLACEHOLDER
        
        <div class="card">
            <h2>📌 Admin Menu</h2>
            <p class="muted" style="font-size:0.9rem;">Manage viewers, coins, live monitoring, and activity logs from the modules above.</p>
        </div>

        <div class="card">
            <h2>🪙 Coin Integrity</h2>
            {% if integrity.error %}
            <div class="notice-danger">Failed to read coin data: {{ integrity.error }}</div>
            {% else %}
            <div class="muted" style="font-size: 0.82rem; margin-bottom: 10px;">
                Database: <strong>{{ integrity.backend }}</strong>
                {% if integrity.last_write_ok %} · last write OK: {{ integrity.last_write_ok }}{% endif %}
            </div>
            {% if integrity.last_write_error %}
            <div class="notice-danger">
                Last gift log write error: <code>{{ integrity.last_write_error }}</code>
            </div>
            {% endif %}
            <div class="stat-grid">
                <div class="stat-box">
                    <div class="muted">Stored total coins (viewers)</div>
                    <div class="stat-number">{{ integrity.stored_total }} c</div>
                </div>
                <div class="stat-box">
                    <div class="muted">Total from gift log (details)</div>
                    <div class="stat-number">{{ integrity.logged_total }} c</div>
                </div>
                <div class="stat-box">
                    <div class="muted">Coins today (WIB)</div>
                    <div class="stat-number">{{ integrity.today_total }} c</div>
                </div>
                <div class="stat-box">
                    <div class="muted">Gift log today (WIB)</div>
                    <div class="stat-number">{{ integrity.today_log_coins }} c</div>
                    <div class="muted" style="font-size: 0.8rem;">{{ integrity.today_log_rows }} rows</div>
                </div>
                <div class="stat-box">
                    <div class="muted">Gift log rows</div>
                    <div class="stat-number">{{ integrity.gift_log_rows }}</div>
                </div>
                <div class="stat-box">
                    <div class="muted">Last gift log</div>
                    <div class="stat-number" style="font-size: 1rem;">{{ integrity.last_log_at or '-' }}</div>
                </div>
            </div>
            {% if integrity.stored_total > 0 and integrity.logged_total == 0 %}
            <div class="notice-danger">
                Coin totals exist ({{ integrity.stored_total }} c) but the gift log is empty.
                <span class="info-i" data-tip="Run 'Test Gift Log Write' to check DB errors, then 'Backfill Gift Log' so old data appears in analytics.">!</span>
            </div>
            {% elif integrity.today_log_rows == 0 and integrity.today_total > 0 %}
            <div class="notice-warning">
                Coins recorded today ({{ integrity.today_total }} c) but no gift log rows yet.
                <span class="info-i" data-tip="If gifts just arrived, wait for the next refresh. Otherwise run 'Test Gift Log Write' and check Activity Log for [GiftLog] messages.">!</span>
            </div>
            {% endif %}
            {% if integrity.stored_total != integrity.logged_total %}
            <div class="notice-warning">
                Difference of {{ integrity.stored_total - integrity.logged_total }} c between stored totals and gift log.
                <span class="info-i" data-tip="Use 'Backfill Gift Log' for missing historical details. 'Recalculate' only aligns totals with existing logs and will not erase totals when the log is empty.">!</span>
            </div>
            {% else %}
            <div class="notice-success">✅ Coin totals match the gift log.</div>
            {% endif %}
            {% if integrity.mismatches %}
            <div class="table-scroll">
            <table>
                <tr><th>Viewer</th><th>Stored</th><th>Gift log</th><th>Difference</th></tr>
                {% for m in integrity.mismatches %}
                <tr>
                    <td><a href="/admin/viewer/{{ m.viewer }}" class="viewer-link">@{{ m.viewer }}</a></td>
                    <td>{{ m.stored }} c</td>
                    <td>{{ m.logged }} c</td>
                    <td>{{ m.stored - m.logged }} c</td>
                </tr>
                {% endfor %}
            </table>
            </div>
            {% endif %}
            <form action="/admin/gift-log-selftest" method="POST" style="display:inline-block; margin-top: 12px; margin-right: 8px;">
                <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                <button type="submit" class="btn-action" style="background:#7c3aed;">🧪 Test Gift Log Write</button>
            </form>
            <form action="/admin/backfill-gift-logs" method="POST" onsubmit="return confirm('Fill historical gift log from daily data and stored starting balances? Generated rows are marked Backfill and will not overwrite original details.');" style="display:inline-block; margin-top: 12px; margin-right: 8px;">
                <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                <button type="submit" class="btn-action" style="background:#b45309;">🧩 Backfill Gift Log</button>
            </form>
            <form action="/admin/recalculate-coins" method="POST" onsubmit="return confirm('Recalculate ALL coin totals from the gift log? Manual totals without logs will be lost.');" style="display:inline-block; margin-top: 12px;">
                <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                <button type="submit" class="btn-save" style="background:#0e7490;">🔄 Recalculate Coin Totals</button>
            </form>
            {% endif %}
        </div>

        <div class="card" style="border-color: #ef4444;">
            <h2 style="color: #ef4444;">⚠️ Danger Zone</h2>
            <form action="/admin/reset-db" method="POST" onsubmit="return confirm('DELETE ALL GIFT AND LIVE SESSION DATA?')">
                <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                <button type="submit" class="btn-danger">🔥 Reset Gift & Live Session Data</button>
            </form>
        </div>
        AUTO_REFRESH_JS_PLACEHOLDER
    </body>
    </html>
    """.replace("BASE_CSS_PLACEHOLDER", BASE_CSS).replace("NAV_HTML_PLACEHOLDER", NAV_HTML).replace("AUTO_REFRESH_JS_PLACEHOLDER", AUTO_REFRESH_JS)
    return render_template_string(html, integrity=integrity)

@admin_bp.route('/gift-log-selftest', methods=['POST'])
def gift_log_selftest():
    result = test_gift_log_write()
    columns = ", ".join(result.get("columns", []) or []) or "-"
    if result.get("ok"):
        msg = (
            f"✅ Gift log write test succeeded ({result.get('backend')}). "
            f"Kolom terpasang: {columns}"
        )
        msg_type = "success"
    else:
        msg = (
            f"❌ Gift log write test failed ({result.get('backend')}): "
            f"{result.get('error')}. Kolom terpasang: {columns}"
        )
        msg_type = "danger"
    return redirect("/admin/data?msg=" + quote_plus(msg[:900]) + "&msg_type=" + msg_type)


@admin_bp.route('/backfill-gift-logs', methods=['POST'])
def backfill_gift_logs():
    result = backfill_gift_logs_from_daily()
    if result.get("error"):
        return redirect(
            "/admin/data?msg=" + quote_plus("Failed backfill gift log: " + str(result["error"]))
            + "&msg_type=danger"
        )
    try:
        from db import log_activity_event
        log_activity_event(
            "system",
            f"Admin backfilled gift logs: daily_rows={result.get('inserted_daily')}, "
            f"daily_coins={result.get('daily_coins')}c, opening_rows={result.get('inserted_opening')}, "
            f"opening_coins={result.get('opening_coins')}c.",
            "",
        )
    except Exception:
        pass
    msg = (
        f"Gift log backfill complete: {result.get('inserted_daily')} daily rows "
        f"({result.get('daily_coins')} c) + {result.get('inserted_opening')} saldo awal "
        f"({result.get('opening_coins')} c)."
    )
    return redirect("/admin/data?msg=" + quote_plus(msg) + "&msg_type=success")


@admin_bp.route('/recalculate-coins', methods=['POST'])
def recalculate_coins():
    result = recalculate_coin_totals()
    if result.get("error"):
        msg = "Failed recalculate: " + str(result["error"])
        return redirect("/admin/data?msg=" + quote_plus(msg) + "&msg_type=danger")
    try:
        from db import log_activity_event
        log_activity_event(
            "system",
            f"Admin recalculated coin totals from gift log (viewers={result.get('viewers')}, total={result.get('total_coins')}c, today={result.get('today_coins')}c).",
            "",
        )
    except Exception:
        pass
    msg = f"Coin totals recalculated: {result.get('viewers')} viewers, total {result.get('total_coins')} c, today {result.get('today_coins')} c."
    return redirect("/admin/data?msg=" + quote_plus(msg) + "&msg_type=success")

@admin_bp.route('/host/<host_name>', methods=['GET'])
def view_host_detail(host_name):
    host_name_upper = host_name.strip().upper()
    try:
        conn = get_db_connection()
        cur = conn.cursor()

        stats = cur.execute("""
            SELECT 
                COUNT(session_id) as total_sessions,
                COALESCE(SUM(total_coins), 0) as grand_total_coins,
                COALESCE(SUM(duration_seconds), 0) as total_duration
            FROM live_sessions 
            WHERE UPPER(scheduled_host) = ?
        """, (host_name_upper,)).fetchone()

        total_sessions = stats[0] if stats else 0
        total_coins = stats[1] if stats else 0
        total_duration_sec = stats[2] if stats else 0

        sessions = cur.execute("""
            SELECT 
                session_id, 
                tiktok_username, 
                start_time, 
                end_time, 
                duration_seconds, 
                total_coins
            FROM live_sessions 
            WHERE UPPER(scheduled_host) = ?
            ORDER BY start_time DESC
        """, (host_name_upper,)).fetchall()

        conn.close()
    except Exception as e:
        return f"<h3>Database Error: {e}</h3>", 500

    html = """
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Host Shift History: {{ host_name }}</title>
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
            <h1>👤 Shift History Details: <span style="color: #38bdf8;">{{ host_name }}</span></h1>
            <a href="/admin/schedule" class="nav-btn">⬅ Back to Schedule</a>
        </div>
        NAV_HTML_PLACEHOLDER

        <div class="stat-grid">
            <div class="stat-box">
                <div style="color: #94a3b8; font-size: 0.85rem;">TOTAL SHIFT CONSISTENCY</div>
                <div class="stat-number">{{ total_sessions }} Sessions</div>
            </div>
            <div class="stat-box">
                <div style="color: #94a3b8; font-size: 0.85rem;">TOTAL COINS EARNED</div>
                <div class="stat-number" style="color: #eab308;">{{ total_coins }} c</div>
            </div>
            <div class="stat-box">
                <div style="color: #94a3b8; font-size: 0.85rem;">TOTAL STREAMING DURATION</div>
                <div class="stat-number" style="color: #22c55e;">
                    {{ total_duration_sec // 3600 }}h {{ (total_duration_sec % 3600) // 60 }}m
                </div>
            </div>
        </div>

        <div class="card">
            <h2>📜 Live Session History for Host {{ host_name }}</h2>
            <table>
                <tr>
                    <th>Channel (@)</th>
                    <th>Start Time</th>
                    <th>End Time</th>
                    <th>Live Duration</th>
                    <th>Coins Earned</th>
                </tr>
                {% for s in sessions %}
                <tr>
                    <td>@{{ s[1] }}</td>
                    <td>{{ s[2] }}</td>
                    <td>{{ s[3] or '🔴 Still Live' }}</td>
                    <td>
                        {% if s[4] > 0 %}
                            {{ s[4] // 3600 }}h {{ (s[4] % 3600) // 60 }}m {{ s[4] % 60 }}s
                        {% else %}
                            -
                        {% endif %}
                    </td>
                    <td><span class="badge" style="background: #ca8a04;">{{ s[5] }} c</span></td>
                </tr>
                {% else %}
                <tr><td colspan="5">No live shift history for this host yet.</td></tr>
                {% endfor %}
            </table>
        </div>
        AUTO_REFRESH_JS_PLACEHOLDER
    </body>
    </html>
    """.replace("BASE_CSS_PLACEHOLDER", BASE_CSS).replace("NAV_HTML_PLACEHOLDER", NAV_HTML).replace("AUTO_REFRESH_JS_PLACEHOLDER", AUTO_REFRESH_JS)

    return render_template_string(
        html, 
        host_name=host_name_upper, 
        total_sessions=total_sessions, 
        total_coins=total_coins, 
        total_duration_sec=total_duration_sec, 
        sessions=sessions
    )

@admin_bp.route('/viewers', methods=['GET'])
def view_viewers():
    wib = pytz.timezone('Asia/Jakarta')
    today_str = datetime.now(wib).strftime('%Y-%m-%d')
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        viewers = cur.execute("""
            SELECT 
                g.tiktok_user, 
                g.display_name, 
                g.total_coins,
                NULL as active_channel,
                COALESCE(d.coins, 0) as today_coins
            FROM tiktok_gifts g
            LEFT JOIN daily_tiktok_gifts d ON LOWER(d.tiktok_user) = LOWER(g.tiktok_user) AND d.date = ?
            ORDER BY g.total_coins DESC
        """, (today_str,)).fetchall()

        # "Watching stream": viewer has gift activity in an ongoing live session
        # (end_time IS NULL) on a target account confirmed live in the runtime snapshot.
        # No TikTok join/presence events are available, so this is based on recent gift activity.
        live_snapshot = get_live_snapshot() or {}
        live_accounts = [str(k).lower().lstrip("@") for k in live_snapshot.keys() if k]
        watching = {}  # viewer_username -> (target_account, last_activity)
        if live_accounts:
            placeholders = ",".join(["?"] * len(live_accounts))
            rows = cur.execute(f"""
                SELECT
                    LOWER(g.viewer_username) AS viewer,
                    LOWER(COALESCE(NULLIF(g.target_username, ''), s.tiktok_username)) AS target,
                    MAX(COALESCE(g.log_datetime, g.created_at, '')) AS last_activity
                FROM gift_logs g
                JOIN live_sessions s ON s.session_id = g.session_id
                WHERE s.end_time IS NULL
                  AND LOWER(s.tiktok_username) IN ({placeholders})
                GROUP BY LOWER(g.viewer_username), LOWER(COALESCE(NULLIF(g.target_username, ''), s.tiktok_username))
            """, tuple(live_accounts)).fetchall()
            for viewer_u, target_u, last_dt in rows:
                if not viewer_u or not target_u:
                    continue
                prev = watching.get(viewer_u)
                if not prev or str(last_dt or "") >= str(prev[1] or ""):
                    watching[viewer_u] = (target_u, last_dt)

        conn.close()

        enriched = []
        for v in viewers:
            username = str(v[0] or "").lower().lstrip("@")
            w = watching.get(username)
            if w:
                active_channel = w[0]          # stream/account being watched
                last_activity = w[1] or ""
            else:
                active_channel = None
                last_activity = ""
            enriched.append((v[0], v[1], v[2], active_channel, v[4], last_activity))
        viewers = enriched
    except Exception as e:
        return f"<h3>Database Error: {e}</h3>", 500

    html = """
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Viewer & Coin List</title>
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
            <h1>👥 Viewer & Coin List</h1>
        </div>
        NAV_HTML_PLACEHOLDER

        <div class="card">
            <h2>Viewer List</h2>
            <div class="table-scroll">
            <table>
                <tr>
                    <th>Username (@)</th>
                    <th>Viewer Name</th>
                    <th>Total Coins</th>
                    <th>Today (WIB)</th>
                    <th>Realtime Live Status</th>
                    <th>Edit Coins</th>
                </tr>
                {% for v in viewers %}
                <tr>
                    <td>
                        <a href="/admin/viewer/{{ v[0] }}" class="viewer-link" title="Click to view coin details">@{{ v[0] }} ↗</a>
                    </td>
                    <td>
                        <a href="/admin/viewer/{{ v[0] }}" class="viewer-link" title="Click to view coin details">{{ v[1] or v[0] }} ↗</a>
                    </td>
                    <td><span class="badge" style="background: #ca8a04;">{{ v[2] }} c</span></td>
                    <td>{{ v[4] }} c</td>
                    <td>
                        {% if v[3] %}
                        <a href="https://www.tiktok.com/@{{ v[3] }}/live" target="_blank" class="badge badge-active" title="Active in live (last gift: {{ v[5] or '-' }})">👀 Watching @{{ v[3] }} ↗</a>
                        {% else %}
                        <span class="badge badge-inactive">Not detected</span>
                        {% endif %}
                    </td>
                    <td>
                        <form action="/admin/edit-coin" method="POST" class="edit-form">
                            <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                            <input type="hidden" name="tiktok_user" value="{{ v[0] }}">
                            <input type="number" name="new_coins" value="{{ v[2] }}" required>
                            <button type="submit" class="icon-btn" title="Save" aria-label="Save">💾</button>
                        </form>
                    </td>
                </tr>
                {% else %}
                <tr><td colspan="6">No viewer data recorded yet.</td></tr>
                {% endfor %}
            </table>
            </div>
        </div>
        AUTO_REFRESH_JS_PLACEHOLDER
    </body>
    </html>
    """.replace("BASE_CSS_PLACEHOLDER", BASE_CSS).replace("NAV_HTML_PLACEHOLDER", NAV_HTML).replace("AUTO_REFRESH_JS_PLACEHOLDER", AUTO_REFRESH_JS)
    return render_template_string(html, viewers=viewers)

@admin_bp.route('/viewer/<tiktok_user>', methods=['GET'])
def view_viewer_detail(tiktok_user):
    user_clean = tiktok_user.strip().lower().lstrip("@")
    wib = pytz.timezone('Asia/Jakarta')
    today_str = datetime.now(wib).strftime('%Y-%m-%d')

    try:
        conn = get_db_connection()
        cur = conn.cursor()

        viewer_row = cur.execute("""
            SELECT MAX(display_name), COALESCE(SUM(total_coins), 0)
            FROM tiktok_gifts 
            WHERE LOWER(tiktok_user) = ?
        """, (user_clean,)).fetchone()

        display_name = viewer_row[0] if viewer_row and viewer_row[0] else user_clean
        grand_total_coins = int(viewer_row[1] or 0) if viewer_row else 0

        logged_row = cur.execute("""
            SELECT COUNT(*), COALESCE(SUM(coins), 0)
            FROM gift_logs
            WHERE LOWER(viewer_username) = ?
        """, (user_clean,)).fetchone()
        logged_gift_count = int(logged_row[0] or 0) if logged_row else 0
        logged_total_coins = int(logged_row[1] or 0) if logged_row else 0

        today_row = cur.execute("""
            SELECT coins 
            FROM daily_tiktok_gifts 
            WHERE LOWER(tiktok_user) = ? AND date = ?
        """, (user_clean, today_str)).fetchone()

        today_coins = (today_row[0] or 0) if today_row else 0

        daily_history = cur.execute("""
            SELECT date, coins 
            FROM daily_tiktok_gifts 
            WHERE LOWER(tiktok_user) = ?
            ORDER BY date DESC
        """, (user_clean,)).fetchall()

        gift_logs = cur.execute("""
            SELECT 
                COALESCE(log_date, created_at) as log_date,
                COALESCE(log_time, '') as log_time,
                gift_name, 
                gift_count, 
                coins, 
                COALESCE(target_username, '-') as target_username, 
                COALESCE(NULLIF(host_name, ''), NULLIF(scheduled_host, ''), '-') as scheduled_host
            FROM gift_logs
            WHERE LOWER(viewer_username) = ?
            ORDER BY log_datetime DESC, created_at DESC
            LIMIT 50
        """, (user_clean,)).fetchall()

        conn.close()
    except Exception as e:
        return f"<h3>Database Error: {e}</h3>", 500

    html = """
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Viewer Details: @{{ username }}</title>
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
            <h1>👤 Viewer Details: <span style="color: #38bdf8;">{{ display_name }}</span> (@{{ username }})</h1>
            <a href="/admin/viewers" class="nav-btn">⬅ Back to Viewer List</a>
        </div>
        NAV_HTML_PLACEHOLDER

        <div class="stat-grid">
            <div class="stat-box">
                <div style="color: #94a3b8; font-size: 0.85rem;">TOTAL COINS</div>
                <div class="stat-number" style="color: #eab308;">{{ grand_total_coins }} c</div>
            </div>
            <div class="stat-box">
                <div style="color: #94a3b8; font-size: 0.85rem;">COINS TODAY ({{ today_str }})</div>
                <div class="stat-number" style="color: #22c55e;">{{ today_coins }} c</div>
            </div>
            <div class="stat-box">
                <div style="color: #94a3b8; font-size: 0.85rem;">FROM GIFT LOG ({{ logged_gift_count }} gifts)</div>
                <div class="stat-number">{{ logged_total_coins }} c</div>
            </div>
        </div>

        {% if grand_total_coins != logged_total_coins %}
        <div class="notice-warning">
            ⚠️ Stored total ({{ grand_total_coins }} c) differs from gift log total ({{ logged_total_coins }} c).
            {% if logged_total_coins == 0 and grand_total_coins > 0 %}
                Run <a href="/admin/data"><strong>Backfill Gift Log</strong></a> then <a href="/admin/data">Recalculate Coin Totals</a>.
            {% else %}
                Run <a href="/admin/data">Recalculate Coin Totals</a> to align totals.
            {% endif %}
        </div>
        {% endif %}

        <div class="card">
            <h2>📅 Daily Coin History</h2>
            <div class="table-scroll">
            <table>
                <tr>
                    <th>Date</th>
                    <th>Coin Amount</th>
                </tr>
                {% for d in daily_history %}
                <tr>
                    <td><strong>{{ d[0] }}</strong></td>
                    <td><span class="badge" style="background: #ca8a04;">{{ d[1] }} c</span></td>
                </tr>
                {% else %}
                <tr><td colspan="2">No daily coin records yet.</td></tr>
                {% endfor %}
            </table>
            </div>
        </div>

        <div class="card">
            <h2>🎁 Recent Gift Log</h2>
            <div class="table-scroll">
            <table>
                <tr>
                    <th>Date & Time</th>
                    <th>Gift Name</th>
                    <th>Amount</th>
                    <th>Coins</th>
                    <th>Target Account Spent</th>
                    <th>Detected Host</th>
                </tr>
                {% for g in gift_logs %}
                <tr>
                    <td>{{ g[0] }} {{ g[1] }}</td>
                    <td><strong>{{ g[2] }}</strong></td>
                    <td>{{ g[3] }}x</td>
                    <td><span class="badge">{{ g[4] }} c</span></td>
                    <td>@{{ g[5] }}</td>
                    <td>
                        {% if g[6] != '-' and g[6] != 'Host' %}
                            <a href="/admin/host/{{ g[6] }}" class="host-link" title="Click to view shift history">{{ g[6] }} ↗</a>
                        {% else %}
                            <strong>{{ g[6] }}</strong>
                        {% endif %}
                    </td>
                </tr>
                {% else %}
                <tr><td colspan="6">No gift history recorded yet.</td></tr>
                {% endfor %}
            </table>
            </div>
        </div>
        AUTO_REFRESH_JS_PLACEHOLDER
    </body>
    </html>
    """.replace("BASE_CSS_PLACEHOLDER", BASE_CSS).replace("NAV_HTML_PLACEHOLDER", NAV_HTML).replace("AUTO_REFRESH_JS_PLACEHOLDER", AUTO_REFRESH_JS)

    return render_template_string(
        html,
        username=user_clean,
        display_name=display_name,
        grand_total_coins=grand_total_coins,
        logged_total_coins=logged_total_coins,
        logged_gift_count=logged_gift_count,
        today_coins=today_coins,
        today_str=today_str,
        daily_history=daily_history,
        gift_logs=gift_logs
    )

@admin_bp.route('/monitor', methods=['GET'])
def view_monitor():
    live_snapshot = get_live_snapshot()
    try:
        conn = get_db_connection()
        cur = conn.cursor()

        host_rows = cur.execute("""
            SELECT h.host_id, h.tiktok_username, h.display_name, h.is_active
            FROM hosts h
            ORDER BY h.host_id ASC
        """).fetchall()

        session_rows = cur.execute("""
            SELECT 
                s.session_id, 
                s.tiktok_username, 
                s.start_time, 
                s.end_time, 
                s.duration_seconds, 
                s.total_coins, 
                s.scheduled_host
            FROM live_sessions s
            ORDER BY s.start_time DESC
            LIMIT 300
        """).fetchall()

        conn.close()
    except Exception as e:
        return f"<h3>Database Error: {e}</h3>", 500

    # Current host from the most recent open session (used only as a fallback).
    open_hosts = {}
    for s in session_rows:
        uname = (s[1] or "").lower()
        if s[3] is None and uname not in open_hosts and s[6] and s[6] != "Host":
            open_hosts[uname] = s[6]

    hosts = []
    for h in host_rows:
        uname = (h[1] or "").lower()
        live_item = live_snapshot.get(uname)
        live_host = (live_item or {}).get("host")
        if live_host in (None, "", "Host", "-"):
            live_host = None
        host_name = live_host or open_hosts.get(uname) or "-"
        hosts.append({
            "host_id": h[0],
            "username": h[1],
            "display_name": h[2] or h[1],
            "is_active": bool(h[3]),
            "is_live": bool(live_item),
            "host_name": host_name,
        })

    # Observer/connection diagnostics (rate limits, offline polling, cooldowns...).
    observer_diag = {}
    try:
        from runtime_status import get_observer_diag
        observer_diag = get_observer_diag() or {}
    except Exception:
        observer_diag = {}
    signer_configured = bool((os.environ.get("SIGN_API_KEY") or os.environ.get("TIKTOK_SIGN_API_KEY") or "").strip())
    import time as _time

    def _fmt_retry(seconds):
        try:
            s = max(0, int(seconds or 0))
        except Exception:
            s = 0
        if s <= 0:
            return "sekarang"
        if s >= 3600:
            h = s // 3600
            m = (s % 3600) // 60
            return f"{h} jam {m} menit" if m else f"{h} jam"
        m = max(1, (s + 59) // 60) if s >= 60 else 0
        if s >= 60:
            return f"{m} menit"
        return f"{s} detik"

    conn_states = []
    rate_limited_any = False
    for h in hosts:
        d = observer_diag.get((h["username"] or "").lower(), {}) or {}
        status = (d.get("status") or "unknown").lower()
        wait_seconds = int(d.get("wait_seconds") or 0)
        # Prefer retry_at for a live remaining estimate
        retry_at = d.get("retry_at")
        try:
            if retry_at is not None:
                remaining = int(float(retry_at) - _time.time())
                if remaining > 0:
                    wait_seconds = remaining
        except Exception:
            pass
        # Connected/healthy states must not inherit stale backoff/limit fields
        # from a previous failed attempt (root cause of "10/10 gagal beruntun"
        # showing while a host name was already detected).
        connected_status = status in ("connected", "connected_with_handler_error", "reconnected")
        healthy_status = connected_status or status in (
            "offline", "unavailable", "non_priority_off", "checking", "online_waiting_websocket", "offline_confirmed",
            "waiting_for_slot",
        )
        grace_pending = status == "grace_pending" or bool(d.get("grace_pending"))
        if grace_pending and not wait_seconds:
            try:
                disc_at = str(d.get("disconnected_at") or "")
                grace_secs = int(d.get("grace_seconds") or 600)
                if disc_at:
                    wib = pytz.timezone('Asia/Jakarta')
                    disc_dt = wib.localize(datetime.strptime(disc_at[:19], '%Y-%m-%d %H:%M:%S'))
                    wait_seconds = max(0, grace_secs - int((_time.time() - disc_dt.timestamp()) if False else 0))
                    # compute remaining using wib-aware now
                    from datetime import datetime as _dt
                    now_wib = _dt.now(wib)
                    wait_seconds = max(0, grace_secs - int((now_wib - disc_dt).total_seconds()))
            except Exception:
                pass
        rate_limited = (not healthy_status and not grace_pending) and (
            bool(d.get("rate_limited"))
            or status.startswith("rate_limited")
            or status == "backoff_json_response"
        )
        if rate_limited:
            rate_limited_any = True
        lp = d.get("limit_progress") or {}
        lp_label = "" if (healthy_status or grace_pending) else (lp.get("label") or "").strip()
        attempts = d.get("attempts_since_success")
        if attempts is None:
            attempts = d.get("attempts_total")
        retry_text = _fmt_retry(wait_seconds) if (wait_seconds > 0 and not healthy_status) else ""

        if grace_pending:
            if retry_text:
                label = f"🟠 Grace pending — menunggu {retry_text} (bisa disconnect / host end)"
            else:
                label = "🟠 Grace pending — menunggu konfirmasi offline/reconnect"
        elif status in ("rate_limited_cooldown", "rate_limited_backoff", "backoff_json_response"):
            if retry_text:
                label = f"⏳ Limit/cooldown — coba lagi dalam {retry_text}"
            else:
                label = "⏳ Limit/cooldown"
        elif status == "online_waiting_websocket":
            label = "🟡 Online (probe) — waiting websocket for LiveIntro"
        elif status == "waiting_for_slot":
            label = "🛰️ Waiting for connection slot (studio limit)"
        elif status in ("offline",):
            label = "⚪ Offline (polling)"
        elif status == "offline_confirmed":
            label = "⚫ Offline confirmed (grace selesai)"
        elif status == "unavailable":
            label = "⚪ Offline (akun belum/tidak bisa live)"
        elif status in ("connected", "connected_with_handler_error"):
            label = "🟢 Connected (websocket)"
        elif status == "non_priority_off":
            label = "💤 Paused (non-priority off)"
        elif status in ("error", "error_json_response"):
            label = "🔴 Connection error"
        else:
            label = status.replace("_", " ").capitalize() if status else "Unknown"

        # Build a rough "x/y before next tier/limit" indicator (estimate, not external quota)
        limit_indicator = ""
        if lp_label:
            limit_indicator = f"Estimasi: {lp_label}"
        elif attempts is not None and not healthy_status:
            try:
                limit_indicator = f"Percobaan: {int(attempts)}"
            except Exception:
                pass
        if rate_limited and retry_text and "coba lagi" not in label:
            label = f"{label} — coba lagi dalam {retry_text}"

        conn_states.append({
            "username": h["username"],
            "label": label,
            "status": status,
            "last_error": (d.get("last_error") or "")[:180],
            "connect_mode": d.get("connect_mode") or "normal",
            "intro_preview": (d.get("last_intro_preview") or "")[:200],
            "intro_at": d.get("last_intro_at") or "",
            "intro_source": d.get("last_intro_source") or "",
            "limit_indicator": limit_indicator,
            "retry_text": retry_text,
            "attempts": attempts,
            "rate_limited": rate_limited,
        })

    sessions = []
    unresolved_count = 0
    _now_wib = datetime.now(pytz.timezone('Asia/Jakarta'))
    for s in session_rows:
        uname = (s[1] or "").lower()
        host_val = s[6]
        # A live account may have a real host in runtime (from webhook or
        # LiveIntro) while its DB session still carries the "Host" placeholder.
        # Prefer the confirmed runtime host so the monitor does not report a
        # false host-debt for a stream that is actually live.
        if host_val in (None, "", "Host", "-") and uname in live_snapshot:
            live_host = str((live_snapshot.get(uname) or {}).get("host") or "").strip()
            if live_host and live_host not in ("Host", "-"):
                host_val = live_host
        unresolved = host_val in (None, "", "Host", "-")
        if unresolved:
            unresolved_count += 1
        dur = int(s[4] or 0)
        if s[3] is None and s[2]:
            # Ongoing sessions have no stored duration yet; derive it so the
            # monitor and analytics JS do not show 0/dash for a live stream.
            try:
                started = pytz.timezone('Asia/Jakarta').localize(
                    datetime.strptime(str(s[2])[:19], '%Y-%m-%d %H:%M:%S')
                )
                dur = max(0, int((_now_wib - started).total_seconds()))
            except Exception:
                pass
        sessions.append({
            "session_id": s[0],
            "username": s[1],
            "start_time": s[2],
            "end_time": s[3],
            "duration_seconds": dur,
            "total_coins": s[5] or 0,
            "scheduled_host": host_val,
            "is_live_now": uname in live_snapshot,
            "host_unresolved": unresolved,
        })

    # Host options for resolving "utang host" (unresolved sessions)
    host_options = []
    try:
        from db import get_host_aliases
        conn2 = get_db_connection()
        try:
            rows = conn2.execute(
                "SELECT DISTINCT display_name FROM hosts WHERE display_name IS NOT NULL AND TRIM(display_name) != ''"
            ).fetchall()
            for (n,) in rows:
                if n and str(n).strip() not in ("-", "Host"):
                    host_options.append(str(n).strip())
            rows = conn2.execute(
                "SELECT DISTINCT scheduled_host FROM live_sessions "
                "WHERE scheduled_host IS NOT NULL AND TRIM(scheduled_host) NOT IN ('', '-', 'Host')"
            ).fetchall()
            for (n,) in rows:
                if n and str(n).strip():
                    host_options.append(str(n).strip())
        finally:
            conn2.close()
        try:
            for _alias, hname in (get_host_aliases() or []):
                if hname and str(hname).strip() not in ("-", "Host"):
                    host_options.append(str(hname).strip())
        except Exception:
            pass
    except Exception:
        pass
    host_options = sorted({h for h in host_options if h})

    html = """
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Realtime Live Monitor</title>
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
            <h1>📹 Realtime Live Monitor</h1>
        </div>
        NAV_HTML_PLACEHOLDER

        {% if rate_limited_any %}
        <div class="notice-warning">
            ⚠️ Satu/lebih akun sedang <strong>limit/cooldown sign-server</strong> (EulerStream) atau backoff (respons kosong), sehingga websocket tidak terhubung dan <code>LiveIntroEvent</code> tidak diterima. Lihat kolom <em>Limit / Percobaan</em> untuk estimasi “x/y (kasar)” dan waktu coba lagi (~menit/jam). Tambah API key di
            <a href="https://www.eulerstream.com/pricing" target="_blank" rel="noopener">eulerstream.com/pricing</a>
            atau tunggu cooldown. <em>Refresh/Reset</em> mencoba ulang sekarang (memakai kuota).
        </div>
        {% endif %}

        <div class="card">
            <h2>🔌 Connection Health</h2>
            <div class="section-note">
                Sign API key (EulerStream):
                {% if signer_configured %}
                <span class="badge badge-active">Configured</span>
                {% else %}
                <span class="badge badge-inactive">Not configured</span>
                — set the <code>SIGN_API_KEY</code> environment variable to raise per-account daily limits.
                {% endif %}
            </div>
            <div class="table-scroll">
            <table>
                <tr><th>Account</th><th>Mode</th><th>Status</th><th>Limit / Percobaan (estimasi)</th><th>Last Live Intro (host detection source)</th><th>Last Error</th><th>Action</th></tr>
                {% for c in conn_states %}
                <tr>
                    <td>@{{ c.username }}</td>
                    <td>{{ c.connect_mode }}</td>
                    <td>{{ c.label }}</td>
                    <td style="max-width: 240px; white-space: normal; word-break: break-word;">
                        {% if c.rate_limited and c.retry_text %}
                        <span class="badge" style="background:#92400e; color:#fef3c7;">Limit/cooldown — ~{{ c.retry_text }}</span>
                        {% endif %}
                        {% if c.limit_indicator %}
                        <div class="field-help" title="Estimasi kasar dari backoff/gagal beruntun (bukan kuota pasti EulerStream)">{{ c.limit_indicator }}</div>
                        {% elif c.attempts is not none %}
                        <div class="field-help">Percobaan: {{ c.attempts }}</div>
                        {% else %}
                        <span class="muted">-</span>
                        {% endif %}
                    </td>
                    <td style="max-width: 320px; white-space: normal; word-break: break-word;">
                        {% if c.intro_preview %}
                        <span style="color:#e2e8f0;">{{ c.intro_preview }}</span>
                        <div class="field-help">{{ c.intro_at }} · {{ c.intro_source }}</div>
                        {% else %}
                        <span class="field-help">No LiveIntroEvent output yet</span>
                        {% endif %}
                    </td>
                    <td style="max-width: 280px; white-space: normal; word-break: break-word; color: #94a3b8;">{{ c.last_error or '-' }}</td>
                    <td>
                        <form action="/admin/tiktok-reconnect" method="POST" class="inline-form" onsubmit="return confirm('Reconnect observer untuk @{{ c.username }} sekarang? (pakai kuota)');">
                            <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                            <input type="hidden" name="username" value="{{ c.username }}">
                            <button type="submit" class="btn-action" style="background:#7c3aed;" title="Reconnect akun ini">🔌 Reconnect</button>
                        </form>
                    </td>
                </tr>
                {% else %}
                <tr><td colspan="7">No observer data yet.</td></tr>
                {% endfor %}
            </table>
            </div>
        </div>

        <div class="card">
            <h2>🎙️ TikTok Target Accounts</h2>
            <div style="display: flex; gap: 10px; margin-bottom: 12px; flex-wrap: wrap;">
                <form action="/admin/sync-hosts" method="POST" onsubmit="return confirm('Reorganize and sync the 6 official target accounts with IDs 1-6?');" style="margin: 0;">
                    <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                    <button type="submit" style="background: #15803d; padding: 8px 14px;">🔄 Sync 6 Official Accounts (IDs 1-6)</button>
                </form>
                <form action="/admin/tiktok-reconnect" method="POST" onsubmit="return confirm('Disconnect and reconnect TikTok livestream observers now?');" style="margin: 0;">
                    <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                    <button type="submit" style="background: #7c3aed; padding: 8px 14px;">🔌 Refresh TikTok Connection</button>
                </form>
                <form action="/admin/reset-live-state" method="POST" onsubmit="return confirm('Clear live sessions/announcements/host state and activity logs, then reconnect observers from scratch? Gift totals are not deleted.');" style="margin: 0;">
                    <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                    <button type="submit" style="background: #b45309; padding: 8px 14px;">🧹 Reset Live State & Reconnect</button>
                </form>
            </div>
            <form action="/admin/add-host" method="POST" class="form-grid" style="grid-template-columns: 1fr auto;">
                <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                <input type="text" name="tiktok_username" placeholder="TikTok username (@...) — channel name is fetched automatically" required>
                <button type="submit">+ Add Target Host</button>
            </form>
            <br>
            <div class="table-scroll">
            <table>
                <tr><th>ID</th><th>Username TikTok</th><th>Channel Name</th><th>Live Host</th><th>Realtime Status</th><th>Action</th></tr>
                {% for h in hosts %}
                <tr>
                    <td>{{ h.host_id }}</td>
                    <td>@{{ h.username }}</td>
                    <td>{{ h.display_name }}</td>
                    <td><strong>{{ h.host_name }}</strong>
                        {% if h.is_live and h.host_name == '-' %}
                        <div class="field-help">Waiting for LiveIntro…</div>
                        {% endif %}
                    </td>
                    <td>
                        {% if h.is_live %}
                        <a href="https://www.tiktok.com/@{{ h.username }}/live" target="_blank" class="badge badge-active" title="Click to watch the live">🔴 Live Now ↗</a>
                        {% else %}
                        <span class="badge badge-inactive">Offline</span>
                        {% endif %}
                    </td>
                    <td>
                        <div style="display:flex; gap:6px; flex-wrap:wrap;">
                            <form action="/admin/tiktok-reconnect" method="POST" class="inline-form" onsubmit="return confirm('Reconnect observer untuk @{{ h.username }} sekarang? (pakai kuota)');">
                                <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                                <input type="hidden" name="username" value="{{ h.username }}">
                                <button type="submit" class="btn-action" style="background:#7c3aed;" title="Reconnect akun ini">🔌 Reconnect</button>
                            </form>
                            <form action="/admin/delete-host/{{ h.host_id }}" method="POST" class="inline-form" onsubmit="return confirm('Delete this target?');">
                                <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                                <button type="submit" class="btn-action btn-del">Delete</button>
                            </form>
                        </div>
                    </td>
                </tr>
                {% else %}
                <tr><td colspan="6">No targets registered yet.</td></tr>
                {% endfor %}
            </table>
            </div>
        </div>

        <div class="card">
            <h2>📹 Live Session History</h2>
            {% if unresolved_count %}
            <div class="notice-warning" style="margin-bottom:10px;">
                ⏳ <strong>Host pending: {{ unresolved_count }}</strong> sesi belum terdeteksi nama host-nya.
                Bot akan terus mencoba saat koneksi LiveIntro tersedia; untuk sesi yang sudah lewat, pilih host di kolom <em>Resolve</em> untuk menyelesaikannya.
            </div>
            {% else %}
            <div class="section-note">Host terdeteksi otomatis dari LiveIntro. Jika tidak tertangkap, sesi ditandai sebagai pending dan bisa di-resolve manual.</div>
            {% endif %}
            <div class="table-scroll">
            <table>
                <tr>
                    <th>Username (@)</th>
                    <th>Start</th>
                    <th>End</th>
                    <th>Duration</th>
                    <th>Coins</th>
                    <th>Detected Host</th>
                    <th>Resolve (pending)</th>
                </tr>
                {% for s in sessions %}
                <tr>
                    <td>
                        <a href="https://www.tiktok.com/@{{ s.username }}" target="_blank" class="viewer-link">@{{ s.username }} ↗</a>
                    </td>
                    <td>{{ s.start_time }}</td>
                    <td>
                        {% if s.end_time %}
                            {{ s.end_time }}
                        {% elif s.is_live_now %}
                            <span class="badge badge-active">🔴 Live Now</span>
                        {% else %}
                            <span style="color: #94a3b8; font-style: italic;">No data</span>
                        {% endif %}
                    </td>
                    <td>
                        {% if s.duration_seconds > 0 %}
                            {{ s.duration_seconds // 3600 }}h {{ (s.duration_seconds % 3600) // 60 }}m {{ s.duration_seconds % 60 }}s
                        {% else %}
                            -
                        {% endif %}
                    </td>
                    <td><span class="badge" style="background: #ca8a04;">{{ s.total_coins }} c</span></td>
                    <td>
                        {% if s.scheduled_host and s.scheduled_host != '-' and s.scheduled_host != 'Host' %}
                            <a href="/admin/host/{{ s.scheduled_host }}" class="host-link" title="Click to view shift history">{{ s.scheduled_host }} ↗</a>
                        {% elif s.host_unresolved %}
                            <span class="badge" style="background:#92400e; color:#fef3c7;">⏳ Pending (belum terdeteksi)</span>
                            {% if s.is_live_now %}<div class="field-help">Mencoba deteksi otomatis (LiveIntro)…</div>{% endif %}
                        {% else %}
                            <strong>{{ s.scheduled_host or '-' }}</strong>
                        {% endif %}
                    </td>
                    <td>
                        {% if s.host_unresolved %}
                        <form action="/admin/resolve-session-host" method="POST" class="edit-form" style="gap:4px;">
                            <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                            <input type="hidden" name="session_id" value="{{ s.session_id }}">
                            <input type="text" name="host_name" list="host-options-{{ s.session_id }}" placeholder="Nama host" style="min-width:110px; max-width:150px;">
                            <datalist id="host-options-{{ s.session_id }}">
                                {% for opt in host_options %}<option value="{{ opt }}">{% endfor %}
                            </datalist>
                            <button type="submit" class="icon-btn" title="Simpan host">💾</button>
                        </form>
                        {% else %}
                        <span class="muted">—</span>
                        {% endif %}
                    </td>
                </tr>
                {% else %}
                <tr><td colspan="7">No live session history yet.</td></tr>
                {% endfor %}
            </table>
            </div>
        </div>
        AUTO_REFRESH_JS_PLACEHOLDER
    </body>
    </html>
    """.replace("BASE_CSS_PLACEHOLDER", BASE_CSS).replace("NAV_HTML_PLACEHOLDER", NAV_HTML).replace("AUTO_REFRESH_JS_PLACEHOLDER", AUTO_REFRESH_JS)
    return render_template_string(html, hosts=hosts, sessions=sessions, conn_states=conn_states, rate_limited_any=rate_limited_any, signer_configured=signer_configured, unresolved_count=unresolved_count, host_options=host_options)

# Handlers Form Admin
@admin_bp.route('/add-host', methods=['POST'])
def add_host():
    username = request.form.get("tiktok_username", "").strip().lower().lstrip("@")
    if username:
        display_name = fetch_tiktok_display_name(username)
        if not display_name or display_name == username:
            display_name = get_channel_display_name(username) or username
        conn = get_db_connection()
        conn.execute(
            "INSERT OR REPLACE INTO hosts (tiktok_username, display_name, is_active) VALUES (?, ?, 1)",
            (username, display_name),
        )
        conn.commit()
        conn.close()
    return redirect('/admin/monitor?msg=' + quote_plus('Host ditambahkan/diperbarui.') + '&msg_type=success')


@admin_bp.route('/delete-host/<int:host_id>', methods=['POST'])
def delete_host(host_id):
    conn = get_db_connection()
    conn.execute("DELETE FROM hosts WHERE host_id = ?", (host_id,))
    conn.commit()
    conn.close()
    return redirect('/admin/monitor?msg=' + quote_plus('Host dihapus.') + '&msg_type=success')


@admin_bp.route('/resolve-session-host', methods=['POST'])
def resolve_session_host():
    """Resolve host-detection debt by manually assigning a host to a session."""
    from db import update_live_session_host, set_current_host_for_account
    try:
        session_id = int(request.form.get("session_id") or 0)
    except Exception:
        session_id = 0
    host_name = (request.form.get("host_name") or "").strip()
    if not session_id or not host_name or host_name in ("-", "Host"):
        return redirect('/admin/monitor?msg=' + quote_plus('Pilih/isi nama host untuk menyelesaikan pending sesi ini.') + '&msg_type=warning')

    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT tiktok_username, end_time, scheduled_host FROM live_sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return redirect('/admin/monitor?msg=' + quote_plus('Sesi tidak ditemukan.') + '&msg_type=danger')

    username = (row[0] or "").lower().lstrip("@")
    is_open = row[1] is None
    updated = update_live_session_host(session_id, host_name, allow_closed=True)
    if not updated:
        return redirect('/admin/monitor?msg=' + quote_plus('Gagal memperbarui host sesi.') + '&msg_type=danger')

    # Only update the account's current host when the resolved session is the
    # active one. A closed/old session must not overwrite the host that was
    # detected for a different live stream that is running now.
    live_snapshot = get_live_snapshot() or {}
    live_item = live_snapshot.get(username) or {}
    live_source = str(live_item.get("source") or "")
    live_host = str(live_item.get("host") or "")
    open_id = None
    try:
        from db import get_open_live_session_id
        open_id = get_open_live_session_id(username)
    except Exception:
        pass
    should_update_runtime = (
        is_open
        or open_id == session_id
        or username not in live_snapshot
        or live_host in ("", "Host", "-")
    )
    if should_update_runtime:
        try:
            set_current_host_for_account(username, host_name)
        except Exception:
            pass
        try:
            from runtime_status import set_live
            set_live(username, host_name, source="manual_resolve")
        except Exception:
            pass
    elif live_host and live_host not in ("Host", "-") and live_host != host_name:
        print(
            f"[Admin] Resolved closed session {session_id} -> {host_name} but @{username} "

            f"is live with host {live_host}; runtime host left unchanged (source={live_source})."
        )

    try:
        log_activity_event(
            "host_detected",
            f"Host pending resolved manually: session {session_id} @{username} -> {host_name} (was: {row[2] or 'Host'}).",
            username,
        )
    except Exception:
        pass

    return redirect('/admin/monitor?msg=' + quote_plus(f'Host pending sesi #{session_id} diselesaikan: {host_name}.') + '&msg_type=success')

@admin_bp.route('/edit-coin', methods=['POST'])
def edit_coin():
    username = request.form.get("tiktok_user", "").strip().lower().lstrip("@")
    raw_coins = request.form.get("new_coins", "").strip()
    try:
        new_coins = max(0, int(raw_coins or 0))
    except (TypeError, ValueError):
        return redirect('/admin/viewers?msg=' + quote_plus('Invalid coin value (must be a number).') + '&msg_type=danger')
    if not username:
        return redirect('/admin/viewers?msg=' + quote_plus('Username viewer kosong.') + '&msg_type=danger')
    old_coins = 0
    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT COALESCE(MAX(display_name), ?), COALESCE(SUM(total_coins), 0) "
            "FROM tiktok_gifts WHERE LOWER(tiktok_user) = ?",
            (username, username),
        ).fetchone()
        display = (row[0] if row and row[0] else username)
        old_coins = int(row[1] or 0) if row else 0
        # Keep a single, lowercase row per viewer.
        conn.execute("DELETE FROM tiktok_gifts WHERE LOWER(tiktok_user) = ?", (username,))
        conn.execute(
            "INSERT INTO tiktok_gifts (tiktok_user, display_name, total_coins) VALUES (?, ?, ?)",
            (username, display, new_coins),
        )
        conn.commit()
    finally:
        conn.close()
    try:
        from db import log_activity_event
        log_activity_event(
            "system",
            f"Admin set coins for @{username}: {old_coins}c -> {new_coins}c (all-time; gift log unchanged).",
            username,
        )
    except Exception:
        pass
    return redirect('/admin/viewers?msg=' + quote_plus(f'Coins @{username} diperbarui: {old_coins} c -> {new_coins} c.') + '&msg_type=success')

@admin_bp.route('/sync-hosts', methods=['POST'])
def sync_hosts_action():
    # The explicit button re-enables the official accounts; startup sync does not.
    sync_valid_hosts(reactivate=True)
    return redirect('/admin/monitor?msg=' + quote_plus('Host sync complete.') + '&msg_type=success')

@admin_bp.route('/activity', methods=['GET'])
def view_activity():
    category = (request.args.get('category') or 'operational').strip().lower()
    if category not in ('operational', 'technical'):
        category = 'operational'
    channel_filter = (request.args.get('channel') or '').strip().lower().lstrip('@')
    search = (request.args.get('search') or '').strip()
    level = (request.args.get('level') or '').strip().lower()
    if level not in ('info', 'warning', 'error', ''):
        level = ''
    try:
        limit = int(request.args.get('limit') or 200)
    except Exception:
        limit = 200
    limit = max(20, min(limit, 1000))

    logs = get_activity_logs(limit=limit, channel_filter=channel_filter, category=category, level=level, search=search)
    gift_activities = []
    if category == 'operational':
        gift_activities = get_recent_gift_activities(limit=100, channel_filter=channel_filter)
    all_hosts = get_active_hosts()
    if not all_hosts:
        all_hosts = ['georgevilora', 'clarissadreams', 'juliannedreams', 'franklyndreams', 'stefannyalisha', 'dummydreamsentertaiment']

    download_qs = {
        'category': category,
        'channel': channel_filter,
        'search': search,
        'level': level,
        'limit': 5000,
    }
    qs_items = []
    for k, v in download_qs.items():
        if v in ('', None):
            continue
        qs_items.append(f"{k}={quote_plus(str(v))}")
    download_qs_str = "&".join(qs_items)

    html = r"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Activity Logs</title>
        <style>BASE_CSS_PLACEHOLDER
        .tabs { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 14px; }
        .tab { display: inline-flex; align-items: center; gap: 8px; padding: 8px 14px; border-radius: 999px; text-decoration: none; font-weight: 600; font-size: 0.9rem; background: #1e293b; color: #cbd5e1; border: 1px solid #334155; }
        .tab.active { background: #0ea5e9; color: #fff; border-color: #38bdf8; }
        .tab.tech.active { background: #f59e0b; color: #111827; border-color: #fbbf24; }
        .filters { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; align-items: end; }
        .filters label { font-size: 0.8rem; color: #94a3b8; display: block; margin-bottom: 4px; }
        .filters input, .filters select { width: 100%; }
        .toolbar { display:flex; gap:8px; align-items:center; flex-wrap:wrap; }
        .lvl-info { color:#38bdf8; background: rgba(56,189,248,.12); }
        .lvl-warning { color:#f59e0b; background: rgba(245,158,11,.14); }
        .lvl-error { color:#f87171; background: rgba(248,113,113,.14); }
        .meta-muted { color:#94a3b8; font-size:0.8rem; }
        .src-chip { color:#94a3b8; font-size:0.72rem; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; margin-left: 8px; white-space: nowrap; }
        </style>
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
            <h1>📊 Activity Logs</h1>
            <div class="toolbar">
                <a class="btn-action" style="background:#0ea5e9;color:#fff;" href="/admin/activity/download?{{ download_qs_str }}&format=txt">⬇ Download {{ 'Technical' if category=='technical' else 'Operational' }} (.txt)</a>
                <a class="btn-action" style="background:#334155;color:#fff;" href="/admin/activity/download?{{ download_qs_str }}&format=json">JSON</a>
                <form action="/admin/clear-activity-logs" method="POST" onsubmit="return confirm('Clear {{ category }} logs only?');" style="margin:0;">
                    <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
                    <input type="hidden" name="category" value="{{ category }}">
                    <button type="submit" class="btn-danger" style="padding: 6px 12px; font-size: 0.8rem;">🗑️ Clear {{ 'Technical' if category=='technical' else 'Operational' }}</button>
                </form>
            </div>
        </div>
        NAV_HTML_PLACEHOLDER

        <div class="card" style="margin-bottom: 16px; padding: 16px 20px;">
            <div class="tabs">
                <a class="tab {% if category=='operational' %}active{% endif %}" href="/admin/activity?category=operational&channel={{ current_filter|urlencode }}&search={{ search|urlencode }}&level={{ level|urlencode }}&limit={{ limit }}">🧭 Operasional</a>
                <a class="tab tech {% if category=='technical' %}active{% endif %}" href="/admin/activity?category=technical&channel={{ current_filter|urlencode }}&search={{ search|urlencode }}&level={{ level|urlencode }}&limit={{ limit }}">🛠️ Teknikal</a>
            </div>
            <p style="color:#94a3b8; font-size:0.85rem; margin: 0 0 12px 0;">
                {% if category == 'operational' %}
                Log operasional: aktivitas sistem/bisnis, tracking live, gift, perubahan admin, verifikasi, reconnect, dan event penting.
                {% else %}
                Log teknikal: error, warning, kegagalan koneksi, timeout, crash/exception, dan diagnostik untuk debugging.
                {% endif %}
            </p>
            <form method="GET" action="/admin/activity">
                <input type="hidden" name="category" value="{{ category }}">
                <div class="filters">
                    <div>
                        <label for="channel_filter">Account / Channel</label>
                        <select name="channel" id="channel_filter">
                            <option value="" {% if not current_filter %}selected{% endif %}>🌐 All Accounts</option>
                            {% for h in all_hosts %}
                            <option value="{{ h }}" {% if current_filter == h %}selected{% endif %}>@{{ h }}</option>
                            {% endfor %}
                        </select>
                    </div>
                    <div>
                        <label for="search">Search</label>
                        <input type="text" id="search" name="search" value="{{ search }}" placeholder="message, event, source, @user">
                    </div>
                    <div>
                        <label for="level">Level</label>
                        <select name="level" id="level">
                            <option value="" {% if not level %}selected{% endif %}>All levels</option>
                            <option value="info" {% if level=='info' %}selected{% endif %}>Info</option>
                            <option value="warning" {% if level=='warning' %}selected{% endif %}>Warning</option>
                            <option value="error" {% if level=='error' %}selected{% endif %}>Error</option>
                        </select>
                    </div>
                    <div>
                        <label for="limit">Rows</label>
                        <select name="limit" id="limit">
                            {% for n in [100,200,500,1000] %}
                            <option value="{{ n }}" {% if limit==n %}selected{% endif %}>{{ n }}</option>
                            {% endfor %}
                        </select>
                    </div>
                    <div class="toolbar" style="align-self:end;">
                        <button type="submit" class="btn-action" style="background:#0284c7;color:#fff;">Apply</button>
                        <a href="/admin/activity?category={{ category }}" class="btn-action" style="background:#334155;color:#fff;">Reset</a>
                    </div>
                </div>
            </form>
            <div style="margin-top:10px;" class="meta-muted">
                Showing <strong>{{ logs|length }}</strong> {{ category }} log entries{% if category=='operational' %} and <strong>{{ gift_activities|length }}</strong> recent gifts{% endif %}.
            </div>
        </div>

        {% if category == 'operational' %}
        <div class="card">
            <h2>🎁 Recent Incoming Gifts</h2>
            <p style="color: #94a3b8; font-size: 0.85rem; margin-bottom: 14px;">
                Realtime gift history for the selected account filter.
            </p>
            <table>
                <tr>
                    <th style="width: 50px;">NO</th>
                    <th>DATE & TIME (WIB)</th>
                    <th>ACCOUNT NAME (CHANNEL)</th>
                    <th>HOST</th>
                    <th>USER (DONOR)</th>
                    <th>GIFT NAME</th>
                    <th>COIN AMOUNT</th>
                    <th>CURRENT TOTAL COINS</th>
                </tr>
                {% for g in gift_activities %}
                <tr>
                    <td>{{ loop.index }}</td>
                    <td><span style="color: #94a3b8; font-family: monospace;">{{ g[1] }}</span></td>
                    <td>
                        <strong>{{ g[3] }}</strong>
                        <span style="color: #38bdf8; font-size: 0.8rem; display: block;">@{{ g[2] }}</span>
                    </td>
                    <td><span class="badge" style="background: #7c3aed;">{{ g[10] or 'Host' }}</span></td>
                    <td>
                        <strong style="color: #f8fafc;">{{ g[5] }}</strong>
                        <span style="color: #94a3b8; font-size: 0.8rem; display: block;">@{{ g[4] }}</span>
                    </td>
                    <td><span class="badge" style="background: #0284c7;">{{ g[6] }} {% if g[7] > 1 %}(x{{ g[7] }}){% endif %}</span></td>
                    <td><span class="badge" style="background: #ca8a04; font-weight: bold;">+{{ g[8] }} c</span></td>
                    <td><span class="badge" style="background: #15803d; font-weight: bold;">{{ g[9] }} c</span></td>
                </tr>
                {% else %}
                <tr>
                    <td colspan="8" style="text-align: center; color: #64748b; padding: 20px;">No gift activity recorded for this filter yet.</td>
                </tr>
                {% endfor %}
            </table>
        </div>
        {% endif %}

        <div class="card">
            <div style="display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; margin-bottom: 8px;">
                <h2 style="margin:0;">{% if category=='technical' %}🛠️ Technical Log Feed{% else %}📜 Operational Activity Feed{% endif %}</h2>
                <div class="meta-muted">Download includes current filters and metadata.</div>
            </div>
            <div class="terminal-container" id="terminal-feed">
                {% for log in logs %}
                {% set lvl = (log[6] if log|length > 6 else 'info') %}
                {% set src = (log[7] if log|length > 7 else '') %}
                <div class="terminal-row" data-log-ts="{{ log[4] }}" data-log-type="{{ log[1] }}" data-log-msg="{{ log[3]|e }}">
                    <span style="color: #64748b; font-size: 0.75rem; min-width: 140px;">[{{ log[4] }}]</span>
                    {% if lvl == 'error' or log[1] in ['error','critical','crash','exception','failed','failure','timeout'] %}
                        <span class="log-tag-disconnect">ERROR</span>
                    {% elif lvl == 'warning' or log[1] in ['warning','warn'] %}
                        <span class="log-tag-gift" style="color:#f59e0b; background: rgba(245,158,11,0.14);">WARN</span>
                    {% elif log[1] == 'connect' %}
                        <span class="log-tag-connect">CONNECT</span>
                    {% elif log[1] == 'disconnect' %}
                        <span class="log-tag-disconnect">DISCONNECT</span>
                    {% elif log[1] == 'host_detected' %}
                        <span class="log-tag-gift" style="color: #38bdf8; background: rgba(56, 189, 248, 0.1);">HOST</span>
                    {% elif log[1] == 'host_check' %}
                        <span class="log-tag-gift" style="color: #a78bfa; background: rgba(167, 139, 250, 0.12);">HOST CHECK</span>
                    {% elif log[1] == 'gift' %}
                        <span class="log-tag-gift">🎁 GIFT</span>
                    {% elif log[1] == 'reconnect' %}
                        <span class="log-tag-gift" style="color: #f59e0b; background: rgba(245, 158, 11, 0.12);">RECONNECT</span>
                    {% elif log[1] == 'system' %}
                        <span class="log-tag-gift" style="color: #94a3b8; background: rgba(148, 163, 184, 0.12);">SYSTEM</span>
                    {% elif log[1] == 'tier_reset' %}
                        <span class="log-tag-gift" style="color: #f472b6; background: rgba(244, 114, 182, 0.12);">TIER</span>
                    {% elif log[1] == 'webhook' %}
                        <span class="log-tag-gift" style="color: #22d3ee; background: rgba(34, 211, 238, 0.12);">WEBHOOK</span>
                    {% elif log[1] == 'technical' %}
                        <span class="log-tag-gift" style="color:#f59e0b; background: rgba(245,158,11,0.14);">TECH</span>
                    {% else %}
                        <span class="log-tag-gift" style="color: #e2e8f0; background: rgba(226, 232, 240, 0.08);">{{ log[1]|upper }}</span>
                    {% endif %}
                    <span style="color: #f8fafc; white-space: pre-wrap; word-break: break-word; flex: 1;">{{ log[3] }}</span>
                    <span class="src-chip">{% if log[2] %}@{{ log[2] }} · {% endif %}{{ src or 'activity' }}</span>
                </div>
                {% else %}
                <div style="color: #64748b; font-style: italic; padding: 24px; text-align: center;">
                    No {{ category }} logs for this filter yet.
                </div>
                {% endfor %}
            </div>
        </div>

        AUTO_REFRESH_JS_PLACEHOLDER
    </body>
    </html>
    """.replace("BASE_CSS_PLACEHOLDER", BASE_CSS).replace("NAV_HTML_PLACEHOLDER", NAV_HTML).replace("AUTO_REFRESH_JS_PLACEHOLDER", AUTO_REFRESH_JS)
    return render_template_string(
        html,
        logs=logs,
        gift_activities=gift_activities,
        all_hosts=all_hosts,
        current_filter=channel_filter,
        category=category,
        search=search,
        level=level,
        limit=limit,
        download_qs_str=download_qs_str,
    )


@admin_bp.route('/logs', methods=['GET'])
def view_logs():
    """JSON tail of the bot log file (admin-only via global auth hook).

    Query params:
      lines  - how many recent lines to include (1-3000, default 300)
      level  - all | info | warning | error | (any substring filter)
      search - only lines containing this text
    """
    from flask import jsonify, request
    from log_setup import tail_log, get_build_info

    try:
        line_count = int(request.args.get('lines', 100))
    except (TypeError, ValueError):
        line_count = 100
    line_count = max(1, min(line_count, 100))
    level = (request.args.get('level') or 'all').strip()
    search = (request.args.get('search') or '').strip() or None

    text, matched = tail_log(line_count, level, search)
    payload_lines = [ln for ln in (text or '').splitlines() if ln.strip()]

    try:
        info = get_build_info() or {}
    except Exception:
        info = {}

    return jsonify({
        'ok': True,
        'matched': int(matched or 0),
        'returned': len(payload_lines),
        'level': level,
        'search': search,
        'env': info.get('env'),
        'version': info.get('version'),
        'lines': payload_lines,
    })

