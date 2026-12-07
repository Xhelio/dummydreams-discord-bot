"""Operational admin actions: build info, logs, database, live state."""

from . import admin_bp
from .common import (
    clear_activity_logs,
    clear_all_live,
    export_activity_logs,
    get_db_connection,
    quote_plus,
    redirect,
    request,
    request_tiktok_reconnect,
    reset_live_state,
)

@admin_bp.route('/build-info', methods=['GET'])
def build_info():
    from flask import jsonify
    try:
        from log_setup import get_build_info
        info = get_build_info() or {}
    except Exception:
        info = {}
    return jsonify({
        "env": info.get("env") or "stable",
        "version": info.get("version") or "unknown",
        "commit": info.get("commit") or info.get("version") or "unknown",
    })


@admin_bp.route('/clear-activity-logs', methods=['POST'])
def clear_activity():
    category = (request.form.get('category') or request.args.get('category') or 'operational').strip().lower()
    if category not in ('operational', 'technical', 'all'):
        category = 'operational'
    clear_activity_logs(None if category == 'all' else category)
    label = 'All logs' if category == 'all' else ('Technical logs' if category == 'technical' else 'Operational logs')
    target = category if category in ('operational', 'technical') else 'operational'
    return redirect(f'/admin/activity?category={quote_plus(target)}&msg=' + quote_plus(f'{label} cleared.') + '&msg_type=success')


@admin_bp.route('/activity/download', methods=['GET'])
def download_activity():
    from flask import Response
    import json as _json
    import csv
    import io
    from datetime import datetime as _dt
    category = (request.args.get('category') or 'operational').strip().lower()
    if category not in ('operational', 'technical', 'all'):
        category = 'operational'
    channel_filter = (request.args.get('channel') or '').strip().lower().lstrip('@')
    search = (request.args.get('search') or '').strip()
    level = (request.args.get('level') or '').strip().lower()
    if level not in ('info', 'warning', 'error', ''):
        level = ''
    fmt = (request.args.get('format') or 'txt').strip().lower()
    if fmt not in ('txt', 'json', 'csv'):
        fmt = 'txt'
    try:
        limit = int(request.args.get('limit') or 5000)
    except Exception:
        limit = 5000
    limit = max(1, min(limit, 20000))

    rows = export_activity_logs(limit=limit, channel_filter=channel_filter, category=category, level=level, search=search)
    generated_at = _dt.now().strftime('%Y-%m-%d %H:%M:%S')
    try:
        from log_setup import get_build_info
        build = get_build_info() or {}
    except Exception:
        build = {}
    meta = {
        'generated_at': generated_at,
        'category': category,
        'channel_filter': channel_filter or None,
        'search': search or None,
        'level': level or None,
        'limit': limit,
        'returned': len(rows),
        'build': build,
    }

    if fmt == 'json':
        items = []
        for r in rows:
            items.append({
                'log_id': r[0], 'event_type': r[1], 'account': r[2], 'message': r[3], 'created_at': r[4],
                'category': r[5] if len(r) > 5 else category,
                'level': r[6] if len(r) > 6 else 'info',
                'source': r[7] if len(r) > 7 else '',
            })
        payload = _json.dumps({'meta': meta, 'logs': items}, ensure_ascii=False, indent=2)
        resp = Response(payload, mimetype='application/json')
        fname = f"activity-{category}-{generated_at.replace(' ','_').replace(':','')}.json"
        resp.headers['Content-Disposition'] = f'attachment; filename="{fname}"'
        return resp

    if fmt == 'csv':
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(['log_id','created_at','category','level','event_type','account','source','message'])
        for r in rows:
            writer.writerow([
                r[0], r[4], (r[5] if len(r)>5 else category), (r[6] if len(r)>6 else 'info'),
                r[1], r[2], (r[7] if len(r)>7 else ''), r[3],
            ])
        resp = Response(out.getvalue(), mimetype='text/csv; charset=utf-8')
        fname = f"activity-{category}-{generated_at.replace(' ','_').replace(':','')}.csv"
        resp.headers['Content-Disposition'] = f'attachment; filename="{fname}"'
        return resp

    lines = []
    lines.append(f"Activity Logs Export ({category})")
    lines.append(f"Generated: {generated_at}")
    if build:
        lines.append(f"Build: env={build.get('env','?')} version={build.get('version','?')} commit={build.get('commit','?')}")
    lines.append(f"Filters: channel={channel_filter or '-'} search={search or '-'} level={level or '-'} limit={limit}")
    lines.append(f"Returned: {len(rows)}")
    lines.append("-" * 80)
    for r in rows:
        cat = r[5] if len(r)>5 else category
        lvl = r[6] if len(r)>6 else 'info'
        src = r[7] if len(r)>7 else ''
        acct = f" @{r[2]}" if r[2] else ""
        lines.append(f"[{r[4]}] [{cat}/{lvl}] [{r[1]}]{acct} ({src}) {r[3]}")
    resp = Response("\n".join(lines) + "\n", mimetype='text/plain; charset=utf-8')
    fname = f"activity-{category}-{generated_at.replace(' ','_').replace(':','')}.txt"
    resp.headers['Content-Disposition'] = f'attachment; filename="{fname}"'
    return resp


@admin_bp.route('/reset-db', methods=['POST'])
def reset_db():
    conn = get_db_connection()
    conn.execute("DELETE FROM gift_logs")
    conn.execute("DELETE FROM live_sessions")
    conn.execute("DELETE FROM tiktok_gifts")
    conn.execute("DELETE FROM daily_tiktok_gifts")
    conn.execute("DELETE FROM active_live_announcements")
    conn.execute("DELETE FROM activity_logs")
    conn.commit()
    conn.close()
    return redirect('/admin/data?msg=' + quote_plus('Database live/gift/log di-reset.') + '&msg_type=warning')

@admin_bp.route('/tiktok-reconnect', methods=['POST'])
def tiktok_reconnect():
    username = (request.form.get("username") or request.args.get("username") or "").strip().lower().lstrip("@")
    try:
        if username:
            targets = request_tiktok_reconnect(username)
            msg = f"Reconnect diminta untuk @{username}."
        else:
            targets = request_tiktok_reconnect()
            msg = "Reconnect observer diminta untuk semua akun target."
        print(f"[Admin] TikTok reconnect requested for: {targets}")
    except Exception as e:
        print(f"[Admin] Failed to request TikTok reconnect: {e}")
        msg = "Gagal meminta reconnect observer."
    return redirect('/admin/monitor?msg=' + quote_plus(msg) + '&msg_type=info')


@admin_bp.route('/reset-live-state', methods=['POST'])
def reset_live_state_route():
    try:
        # Log intent before clearing activity logs so admin action is visible in console/history up to reset point.
        try:
            from db import log_activity_event
            log_activity_event("system", "Admin requested reset live state and reconnect.", "")
        except Exception:
            pass
        reset_live_state(clear_logs=True)
        try:
            clear_all_live()
        except Exception:
            pass
        try:
            from runtime_status import clear_observer_diag
            clear_observer_diag()
        except Exception:
            pass
        # Manual reset changes live sessions/host state; allow the reconfirm
        # path to re-detect host from the next LiveIntro.
        targets = request_tiktok_reconnect(reconfirm_host=True)
        try:
            from db import log_activity_event
            log_activity_event("system", f"Live state reset completed; reconnect requested for: {targets}", "")
        except Exception:
            pass
        print(f"[Admin] Live state reset and TikTok reconnect requested for: {targets}")
    except Exception as e:
        print(f"[Admin] Failed to reset live state/reconnect: {e}")
    return redirect('/admin/monitor?msg=' + quote_plus('Live state di-reset dan reconnect diminta.') + '&msg_type=warning')

