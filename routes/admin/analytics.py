"""Analytics routes, caches, and chart helpers."""

from . import admin_bp
from .common import (
    AUTO_REFRESH_JS,
    BASE_CSS,
    Future,
    NAV_HTML,
    ThreadPoolExecutor,
    datetime,
    get_analytics_account_options,
    get_analytics_date_bounds,
    get_analytics_gift_by_account,
    get_analytics_gift_by_host,
    get_analytics_host_engagement_timeseries,
    get_analytics_host_options,
    get_analytics_session_breakdown,
    get_analytics_sessions,
    get_analytics_summary,
    get_analytics_timeseries,
    get_analytics_top_gift_items,
    get_analytics_viewer_host_spend,
    get_analytics_viewer_ranking,
    get_db_connection,
    os,
    pytz,
    quote_plus,
    render_template_string,
    request,
    threading,
    time,
    timedelta,
)

# Historical hourly profile changes slowly; cache it briefly to avoid scanning
# the full gift/session history on every analytics page refresh.
_ANALYTICS_PROFILE_CACHE = {}
_ANALYTICS_PROFILE_CACHE_INFLIGHT = {}
_ANALYTICS_PROFILE_CACHE_LOCK = threading.Lock()
_ANALYTICS_PROFILE_CACHE_TTL = 60.0

# Filter option lists change infrequently; cache them briefly to avoid two
# additional remote database round-trips on every dashboard refresh.
_ANALYTICS_OPTIONS_CACHE = {}
_ANALYTICS_OPTIONS_CACHE_INFLIGHT = {}
_ANALYTICS_OPTIONS_CACHE_LOCK = threading.Lock()
_ANALYTICS_OPTIONS_CACHE_TTL = 60.0


def _get_cached_analytics_options(name, loader):
    now = time.monotonic()
    with _ANALYTICS_OPTIONS_CACHE_LOCK:
        cached = _ANALYTICS_OPTIONS_CACHE.get(name)
        if cached and now - cached[0] < _ANALYTICS_OPTIONS_CACHE_TTL:
            return list(cached[1])

        future = _ANALYTICS_OPTIONS_CACHE_INFLIGHT.get(name)
        is_owner = future is None
        if is_owner:
            future = Future()
            _ANALYTICS_OPTIONS_CACHE_INFLIGHT[name] = future

    if not is_owner:
        return list(future.result())

    try:
        result = tuple(loader() or ())
    except BaseException as exc:
        with _ANALYTICS_OPTIONS_CACHE_LOCK:
            if _ANALYTICS_OPTIONS_CACHE_INFLIGHT.get(name) is future:
                _ANALYTICS_OPTIONS_CACHE_INFLIGHT.pop(name, None)
        future.set_exception(exc)
        raise

    with _ANALYTICS_OPTIONS_CACHE_LOCK:
        _ANALYTICS_OPTIONS_CACHE[name] = (time.monotonic(), result)
        if _ANALYTICS_OPTIONS_CACHE_INFLIGHT.get(name) is future:
            _ANALYTICS_OPTIONS_CACHE_INFLIGHT.pop(name, None)

    future.set_result(result)
    return list(result)

# Analytics reads are independent and spend most of their time waiting on the
# remote database. Bound concurrency to avoid overwhelming the small Turso
# instance while overlapping network round-trips.
_ANALYTICS_QUERY_EXECUTOR = ThreadPoolExecutor(
    max_workers=2, thread_name_prefix="analytics-query"
)


def _run_analytics_bundle(tasks):
    """Run independent analytics reads concurrently with bounded fan-out.

    tasks maps a stage name to (callable, positional_args, keyword_args).
    Each stage retains its own timing record and database connection.
    """
    submitted_at = time.monotonic()
    futures = {
        stage: _ANALYTICS_QUERY_EXECUTOR.submit(
            _run_analytics_stage, stage, func, *args,
            _submitted_at=submitted_at, **kwargs
        )
        for stage, (func, args, kwargs) in tasks.items()
    }
    return {stage: future.result() for stage, future in futures.items()}


def _run_analytics_stage(stage, func, *args, _submitted_at=None, **kwargs):
    """Run one analytics operation and optionally report executor queue delay."""
    started = time.monotonic()
    queue_wait = (
        max(0.0, started - _submitted_at)
        if _submitted_at is not None else 0.0
    )
    try:
        return func(*args, **kwargs)
    finally:
        elapsed = time.monotonic() - started
        if elapsed >= 0.10 or queue_wait >= 0.10:
            print(
                f"[AnalyticsTiming] stage={stage} "
                f"queue_wait={queue_wait:.3f}s duration={elapsed:.3f}s"
            )



def _get_cached_analytics_profile(start_date, end_date, host=None, account=None, viewer=None):
    key = (str(start_date), str(end_date), host or "", account or "", viewer or "")
    now = time.monotonic()

    # Keep the shared lock limited to cache/in-flight bookkeeping. A remote
    # Turso read must never hold this lock or block unrelated filter keys.
    with _ANALYTICS_PROFILE_CACHE_LOCK:
        cached = _ANALYTICS_PROFILE_CACHE.get(key)
        if cached and now - cached[0] < _ANALYTICS_PROFILE_CACHE_TTL:
            return cached[1]

        future = _ANALYTICS_PROFILE_CACHE_INFLIGHT.get(key)
        is_owner = future is None
        if is_owner:
            future = Future()
            _ANALYTICS_PROFILE_CACHE_INFLIGHT[key] = future

    if not is_owner:
        return future.result()

    try:
        result = get_analytics_timeseries(
            start_date, end_date, "hour_of_day", host, account, viewer
        ) or []
    except BaseException as exc:
        with _ANALYTICS_PROFILE_CACHE_LOCK:
            if _ANALYTICS_PROFILE_CACHE_INFLIGHT.get(key) is future:
                _ANALYTICS_PROFILE_CACHE_INFLIGHT.pop(key, None)
        future.set_exception(exc)
        raise

    with _ANALYTICS_PROFILE_CACHE_LOCK:
        # Bound memory if admins explore many different filter combinations.
        now = time.monotonic()
        if len(_ANALYTICS_PROFILE_CACHE) >= 64:
            expired = [
                cache_key for cache_key, value in _ANALYTICS_PROFILE_CACHE.items()
                if now - value[0] >= _ANALYTICS_PROFILE_CACHE_TTL
            ]
            for cache_key in expired:
                _ANALYTICS_PROFILE_CACHE.pop(cache_key, None)
            if len(_ANALYTICS_PROFILE_CACHE) >= 64:
                _ANALYTICS_PROFILE_CACHE.pop(next(iter(_ANALYTICS_PROFILE_CACHE)))
        _ANALYTICS_PROFILE_CACHE[key] = (now, result)
        if _ANALYTICS_PROFILE_CACHE_INFLIGHT.get(key) is future:
            _ANALYTICS_PROFILE_CACHE_INFLIGHT.pop(key, None)

    future.set_result(result)
    return result


TURSO_URL = os.environ.get("TURSO_DATABASE_URL")
TURSO_TOKEN = os.environ.get("TURSO_AUTH_TOKEN")

def _fmt_duration(seconds) -> str:
    seconds = int(seconds or 0)
    if seconds <= 0:
        return "-"
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}j {minutes}m"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


ANALYTICS_PRESETS = [
    ("today", "Today"),
    ("yesterday", "Yesterday"),
    ("7d", "Last 7 days"),
    ("30d", "Last 30 days"),
    ("90d", "Last 90 days"),
    ("this_week", "This week"),
    ("this_month", "This month"),
    ("last_month", "Last month"),
    ("all", "All time"),
    ("custom", "Custom"),
]


def _parse_iso_date(value, fallback):
    try:
        return datetime.strptime(str(value).strip()[:10], "%Y-%m-%d").date()
    except Exception:
        return fallback


@admin_bp.route('/analytics', methods=['GET'])
def view_analytics():
    wib = pytz.timezone('Asia/Jakarta')
    today = datetime.now(wib).date()

    preset_values = {p[0] for p in ANALYTICS_PRESETS}
    preset = (request.args.get('preset') or '7d').strip()
    if preset not in preset_values:
        preset = '7d'

    if preset == 'custom':
        start_d = _parse_iso_date(request.args.get('start'), today - timedelta(days=6))
        end_d = _parse_iso_date(request.args.get('end'), today)
        if start_d > end_d:
            start_d, end_d = end_d, start_d
    elif preset == 'today':
        start_d = end_d = today
    elif preset == 'yesterday':
        start_d = end_d = today - timedelta(days=1)
    elif preset == '7d':
        start_d, end_d = today - timedelta(days=6), today
    elif preset == '30d':
        start_d, end_d = today - timedelta(days=29), today
    elif preset == '90d':
        start_d, end_d = today - timedelta(days=89), today
    elif preset == 'this_week':
        start_d, end_d = today - timedelta(days=today.weekday()), today
    elif preset == 'this_month':
        start_d, end_d = today.replace(day=1), today
    elif preset == 'last_month':
        first_this = today.replace(day=1)
        last_prev = first_this - timedelta(days=1)
        start_d, end_d = last_prev.replace(day=1), last_prev
    elif preset == 'all':
        candidates = []
        conn = get_db_connection()
        try:
            for sql in (
                "SELECT MIN(log_date) FROM gift_logs WHERE log_date IS NOT NULL AND log_date != ''",
                "SELECT MIN(substr(start_time, 1, 10)) FROM live_sessions WHERE start_time IS NOT NULL AND start_time != ''",
                "SELECT MIN(date) FROM daily_tiktok_gifts WHERE date IS NOT NULL AND date != ''",
            ):
                try:
                    row = conn.execute(sql).fetchone()
                    if row and row[0]:
                        candidates.append(row[0])
                except Exception:
                    continue
        finally:
            conn.close()
        parsed_dates = [d for d in (_parse_iso_date(c, None) for c in candidates) if d]
        start_d = min(parsed_dates) if parsed_dates else today - timedelta(days=29)
        end_d = today
        if start_d > end_d:
            start_d = end_d
    else:
        start_d, end_d = today - timedelta(days=6), today

    start_str = start_d.strftime('%Y-%m-%d')
    end_str = end_d.strftime('%Y-%m-%d')

    host_filter = (request.args.get('host') or '').strip()
    account_filter = (request.args.get('account') or '').strip().lstrip('@')
    viewer_filter = (request.args.get('viewer') or '').strip().lstrip('@')

    days = (end_d - start_d).days + 1
    group_by = (request.args.get('group') or '').strip().lower()
    if group_by not in ('day', 'week', 'month', 'hour_avg'):
        group_by = 'day' if days <= 45 else ('week' if days <= 200 else 'month')

    # Explicit hour-of-day average profile across the selected range.
    if group_by == 'hour_avg':
        chart_group = 'hour_of_day'
        group_label = f'hour of day (avg/day, {days} day{"s" if days != 1 else ""})'
    elif days == 1 and group_by == 'day':
        # Single-day view: show intra-day hourly timeline.
        chart_group = 'hour'
        group_label = 'hourly (within day)'
    else:
        chart_group = group_by
        if chart_group == 'day':
            group_label = 'daily'
        elif chart_group == 'week':
            group_label = 'weekly'
        else:
            group_label = 'monthly'


    chart_type = (request.args.get('chart') or 'bar').strip()
    if chart_type not in ('bar', 'line', 'area'):
        chart_type = 'bar'
    metric = (request.args.get('metric') or 'coins').strip()
    allowed_metrics = ('coins', 'gifts', 'gift_events', 'viewers', 'sessions', 'active_accounts', 'active_hosts')
    if metric not in allowed_metrics:
        metric = 'coins'

    host_arg = host_filter or None
    account_arg = account_filter or None
    viewer_arg = viewer_filter or None

    analytics_started = time.monotonic()
    analytics_results = _run_analytics_bundle({
        "summary": (get_analytics_summary, (start_str, end_str, host_arg, account_arg, viewer_arg), {}),
        "sessions": (get_analytics_sessions, (start_str, end_str, host_arg, account_arg), {}),
        "session_breakdown": (get_analytics_session_breakdown, (start_str, end_str, host_arg, account_arg), {}),
        "timeseries": (get_analytics_timeseries, (start_str, end_str, chart_group, host_arg, account_arg, viewer_arg), {}),
        "host_engagement": (get_analytics_host_engagement_timeseries, (start_str, end_str, chart_group, host_arg, account_arg, viewer_arg), {"limit": 12}),
        "gift_by_host": (get_analytics_gift_by_host, (start_str, end_str, account_arg, viewer_arg), {}),
        "gift_by_account": (get_analytics_gift_by_account, (start_str, end_str, host_arg, viewer_arg), {}),
        "viewer_ranking": (get_analytics_viewer_ranking, (start_str, end_str, host_arg, account_arg, 100), {}),
        "viewer_host_spend": (get_analytics_viewer_host_spend, (start_str, end_str, viewer_arg, host_arg, account_arg, 200), {}),
        "host_options": (_get_cached_analytics_options, ("hosts", get_analytics_host_options), {}),
        "account_options": (_get_cached_analytics_options, ("accounts", get_analytics_account_options), {}),
        "top_gift_items": (get_analytics_top_gift_items, (start_str, end_str, host_arg, account_arg, viewer_arg, 12), {}),
    })
    summary = analytics_results["summary"]
    session_summary = analytics_results["sessions"]
    session_break = analytics_results["session_breakdown"]
    series = analytics_results["timeseries"]
    host_engagement_series = analytics_results["host_engagement"]
    gift_by_host = analytics_results["gift_by_host"]
    gift_by_account = analytics_results["gift_by_account"]
    viewer_rows_raw = analytics_results["viewer_ranking"]
    spend_rows_raw = analytics_results["viewer_host_spend"]
    host_options = analytics_results["host_options"]
    account_options = analytics_results["account_options"]
    top_gift_items_raw = analytics_results["top_gift_items"]
    print(f"[AnalyticsTiming] stage=query_bundle_total duration={time.monotonic() - analytics_started:.3f}s")

    if host_filter:
        analysis_subject = host_filter
        analysis_subject_type = 'Host'
    elif viewer_filter:
        analysis_subject = '@' + viewer_filter
        analysis_subject_type = 'Viewer'
    elif account_filter:
        analysis_subject = '@' + account_filter
        analysis_subject_type = 'Account'
    else:
        analysis_subject = ''
        analysis_subject_type = ''


    def _coin_value(unit_coins, total_coins, item_count):
        try:
            u = int(unit_coins or 0)
        except Exception:
            u = 0
        if u > 0 or not item_count:
            return u
        try:
            return int(round(int(total_coins or 0) / int(item_count)))
        except Exception:
            return 0

    def _int(value):
        try:
            return int(value or 0)
        except Exception:
            return 0

    top_gift_items = []
    try:
        for row in top_gift_items_raw or []:
            try:
                name, unit_coins, item_count, total_coins, transactions, top_sender = row
            except Exception:
                try:
                    name, unit_coins, item_count, total_coins, transactions = row[:5]
                except Exception:
                    # Unknown row shape: skip it instead of failing the page.
                    continue
                top_sender = '-'
            top_gift_items.append({
                'name': name or 'Unknown',
                'unit_coins': _coin_value(unit_coins, total_coins, item_count),
                'count': _int(item_count),
                'coins': _int(total_coins),
                'events': _int(transactions),
                'sender': (top_sender or '-'),
            })
    except Exception as exc:
        print(f"[Analytics] top gift items render failed: {exc}")
        top_gift_items = []

    total_coins = summary.get('coins', 0) or 0

    def _pct(part):
        return round((part / total_coins * 100), 1) if total_coins else 0.0

    host_rows = []
    seen_hosts = set()
    for key, label, coins, gifts, viewers, accounts in gift_by_host:
        k = (key or '').lower()
        sessions, duration = session_break['by_host'].get(k, (0, 0))
        coins = int(coins or 0)
        host_rows.append({
            'key': k,
            'name': label or key or 'Host',
            'coins': coins,
            'gifts': int(gifts or 0),
            'viewers': int(viewers or 0),
            'accounts': int(accounts or 0),
            'sessions': int(sessions or 0),
            'duration': _fmt_duration(duration),
            'pct': _pct(coins),
        })
        seen_hosts.add(k)
    for k, (sessions, duration) in session_break['by_host'].items():
        if k in seen_hosts:
            continue
        host_rows.append({
            'key': k, 'name': k or 'Host', 'coins': 0, 'gifts': 0, 'viewers': 0,
            'accounts': 0, 'sessions': int(sessions or 0), 'duration': _fmt_duration(duration), 'pct': 0.0,
        })
    host_rows.sort(key=lambda r: (r['coins'], r['sessions']), reverse=True)

    account_rows = []
    seen_accounts = set()
    for key, label, coins, gifts, viewers, hosts_count in gift_by_account:
        k = (key or '').lower()
        sessions, duration = session_break['by_account'].get(k, (0, 0))
        coins = int(coins or 0)
        account_rows.append({
            'key': k,
            'name': label or key or k,
            'coins': coins,
            'gifts': int(gifts or 0),
            'viewers': int(viewers or 0),
            'hosts': int(hosts_count or 0),
            'sessions': int(sessions or 0),
            'duration': _fmt_duration(duration),
            'pct': _pct(coins),
        })
        seen_accounts.add(k)
    for k, (sessions, duration) in session_break['by_account'].items():
        if k in seen_accounts:
            continue
        account_rows.append({
            'key': k, 'name': k, 'coins': 0, 'gifts': 0, 'viewers': 0, 'hosts': 0,
            'sessions': int(sessions or 0), 'duration': _fmt_duration(duration), 'pct': 0.0,
        })
    account_rows.sort(key=lambda r: (r['coins'], r['sessions']), reverse=True)

    viewer_rows = [{
        'key': (r[0] or '').lower(),
        'name': r[1] or r[0],
        'coins': int(r[2] or 0),
        'gifts': int(r[3] or 0),
        'hosts': int(r[4] or 0),
        'last_at': r[5] or '-',
        'pct': _pct(int(r[2] or 0)),
    } for r in viewer_rows_raw]

    spend_rows = [{
        'viewer': (r[0] or '').lower(),
        'display': r[1] or r[0],
        'host': r[2] or '-',
        'coins': int(r[3] or 0),
        'gifts': int(r[4] or 0),
        'pct': _pct(int(r[3] or 0)),
    } for r in spend_rows_raw]

    host_max = max([r['coins'] for r in host_rows] + [0])
    account_max = max([r['coins'] for r in account_rows] + [0])

    # Frekuensi/traffic: seberapa sering akun live, host tampil, dan viewer memberi gift.
    freq_account_rows = sorted(account_rows, key=lambda r: (r.get('sessions', 0), r.get('coins', 0)), reverse=True)[:10]
    freq_host_rows = sorted(host_rows, key=lambda r: (r.get('sessions', 0), r.get('coins', 0)), reverse=True)[:10]
    freq_viewer_rows = sorted(viewer_rows, key=lambda r: (r.get('gifts', 0), r.get('coins', 0)), reverse=True)[:10]

    # Baseline/profile: average per clock hour across all days (jam ramai/sepi tendency), respects filters.
    bounds = _run_analytics_stage(
        "date_bounds", get_analytics_date_bounds, host_arg, account_arg, viewer_arg
    )
    if bounds and bounds[0] and bounds[1]:
        profile_start, profile_end = bounds[0], bounds[1]
    else:
        profile_start, profile_end = start_str, end_str
    # The baseline and profile use the same historical hourly series. Fetch it
    # once, and reuse a short-lived cached result across dashboard refreshes.
    hourly_profile_series = _run_analytics_stage(
        "hourly_profile",
        _get_cached_analytics_profile,
        profile_start, profile_end, host_arg, account_arg, viewer_arg,
    )
    hourly_baseline_series = hourly_profile_series if chart_group == 'hour' else []

    chart_payload = {
        'labels': [b['label'] for b in series],
        'keys': [b['key'] for b in series],
        'coins': [b.get('coins', 0) for b in series],
        'gifts': [b.get('gifts', 0) for b in series],
        'gift_events': [b.get('gift_events', 0) for b in series],
        'viewers': [b.get('viewers', 0) for b in series],
        'sessions': [b.get('sessions', 0) for b in series],
        'active_accounts': [b.get('active_accounts', 0) for b in series],
        'active_hosts': [b.get('active_hosts', 0) for b in series],
    }
    hourly_baseline_payload = {
        'labels': [b.get('label', '') for b in (hourly_baseline_series or [])],
        'keys': [b.get('key', '') for b in (hourly_baseline_series or [])],
        'coins': [b.get('coins', 0) for b in (hourly_baseline_series or [])],
        'gifts': [b.get('gifts', 0) for b in (hourly_baseline_series or [])],
        'gift_events': [b.get('gift_events', 0) for b in (hourly_baseline_series or [])],
        'viewers': [b.get('viewers', 0) for b in (hourly_baseline_series or [])],
        'sessions': [b.get('sessions', 0) for b in (hourly_baseline_series or [])],
        'active_accounts': [b.get('active_accounts', 0) for b in (hourly_baseline_series or [])],
        'active_hosts': [b.get('active_hosts', 0) for b in (hourly_baseline_series or [])],
    }
    hourly_profile_payload = {
        'labels': [b.get('label', '') for b in (hourly_profile_series or [])],
        'keys': [b.get('key', '') for b in (hourly_profile_series or [])],
        'coins': [b.get('coins', 0) for b in (hourly_profile_series or [])],
        'gifts': [b.get('gifts', 0) for b in (hourly_profile_series or [])],
        'gift_events': [b.get('gift_events', 0) for b in (hourly_profile_series or [])],
        'viewers': [b.get('viewers', 0) for b in (hourly_profile_series or [])],
        'sessions': [b.get('sessions', 0) for b in (hourly_profile_series or [])],
        'active_accounts': [b.get('active_accounts', 0) for b in (hourly_profile_series or [])],
        'active_hosts': [b.get('active_hosts', 0) for b in (hourly_profile_series or [])],
    }

    def _link(**overrides):
        params = {
            'preset': preset,
            'start': start_str,
            'end': end_str,
            'host': host_filter,
            'account': account_filter,
            'viewer': viewer_filter,
            'group': group_by,
            'metric': metric,
            'chart': chart_type,
        }
        params.update(overrides)
        query = '&'.join(f"{k}={quote_plus(str(v))}" for k, v in params.items() if v)
        return '/admin/analytics' + ('?' + query if query else '')

    html = """
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Analytics</title>
        <style>BASE_CSS_PLACEHOLDER</style>
        <style>
            .analytics-form label { display: flex; flex-direction: column; gap: 4px; font-size: 0.78rem; color: #94a3b8; font-weight: 600; }
            .analytics-form select, .analytics-form input { width: 100%; }
            .analytics-chips { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; margin-bottom: 10px; }
            .analytics-chips .nav-btn { padding: 6px 6px; font-size: 0.76rem; justify-content: center; width: auto; }
            @media (max-width: 760px) {
                .analytics-form .form-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
                .analytics-form .form-grid > label:last-child { grid-column: 1 / -1; }
                .analytics-form .btn-save { margin-bottom: 0; padding: 10px 12px; }
                .analytics-chips { grid-template-columns: repeat(3, minmax(0, 1fr)); }
            }
            .chart-wrap { background: #0b1220; border: 1px solid var(--border); border-radius: 10px; padding: 10px; overflow: hidden; }
            .chart-toolbar { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; margin-bottom: 10px; }
            .chart-toolbar label { color: #94a3b8; font-size: 0.78rem; font-weight: 600; display: flex; align-items: center; gap: 6px; }
            .rank-bar { height: 6px; background: #0b1220; border-radius: 999px; overflow: hidden; margin-top: 5px; min-width: 60px; }
            .rank-bar > span { display: block; height: 100%; background: linear-gradient(90deg, #0284c7, #38bdf8); }
            .analytics-scroll { max-height: 420px; overflow-y: auto; }
            .muted { color: #94a3b8; }
            .share-pill { color: #7dd3fc; font-weight: 700; }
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
            <div>
                <h1>📈 Analytics</h1>
                <p class="page-subtitle">{{ start_str }} to {{ end_str }} (WIB) · {{ days }} day(s) · group: {{ group_label }}</p>
                {% if analysis_subject %}
                <p class="page-subtitle" style="margin-top:4px;"><strong style="color:#7dd3fc;">{{ analysis_subject_type }}:</strong> {{ analysis_subject }} <span class="info-i" data-tip="These charts and tables only include the selected {{ analysis_subject_type|lower }}.">!</span></p>
                {% endif %}
            </div>
            <a class="nav-btn" href="/admin/analytics?preset=7d">🔄 Reset Filter</a>
        </div>
        NAV_HTML_PLACEHOLDER

        <div class="card">
            <div class="card-header">
                <h2>🔎 Filters</h2>
                <span class="info-i" data-tip="All metrics below follow these filters.">!</span>
            </div>
            <div class="analytics-chips">
                <button type="button" class="nav-btn" onclick="applyPreset('today')">Today</button>
                <button type="button" class="nav-btn" onclick="applyPreset('7d')">7 days</button>
                <button type="button" class="nav-btn" onclick="applyPreset('30d')">30 days</button>
                <button type="button" class="nav-btn" onclick="applyPreset('this_month')">This month</button>
                <button type="button" class="nav-btn" onclick="applyPreset('last_month')">Last month</button>
                <button type="button" class="nav-btn" onclick="applyPreset('all')">All</button>
            </div>
            <form method="GET" action="/admin/analytics" class="analytics-form" id="analytics-form">
                <div class="form-grid">
                    <label>Range
                        <select name="preset" id="preset-select">
                            {% for value, label in presets %}
                            <option value="{{ value }}" {% if preset == value %}selected{% endif %}>{{ label }}</option>
                            {% endfor %}
                        </select>
                    </label>
                    <label>From date
                        <input type="date" name="start" value="{{ start_str }}">
                    </label>
                    <label>To date
                        <input type="date" name="end" value="{{ end_str }}">
                    </label>
                    <label>Host
                        <select name="host">
                            <option value="">All hosts</option>
                            {% for h in host_options %}
                            <option value="{{ h }}" {% if host_filter|lower == h|lower %}selected{% endif %}>{{ h }}</option>
                            {% endfor %}
                        </select>
                    </label>
                    <label>TikTok Account
                        <select name="account">
                            <option value="">All accounts</option>
                            {% for a in account_options %}
                            <option value="{{ a }}" {% if account_filter|lower == a|lower %}selected{% endif %}>@{{ a }}</option>
                            {% endfor %}
                        </select>
                    </label>
                    <label>Viewer (optional)
                        <input type="text" name="viewer" value="{{ viewer_filter }}" placeholder="TikTok username">
                    </label>
                    <label>Chart group
                        <select name="group">
                            <option value="day" {% if group_by == 'day' %}selected{% endif %}>Daily</option>
                            <option value="week" {% if group_by == 'week' %}selected{% endif %}>Weekly</option>
                            <option value="month" {% if group_by == 'month' %}selected{% endif %}>Monthly</option>
                            <option value="hour_avg" {% if group_by == 'hour_avg' %}selected{% endif %}>Hour of day (avg)</option>
                        </select>
                    </label>
                    <label>&nbsp;
                        <button type="submit" class="btn-save" style="background:#0e7490;">Apply Filter</button>
                    </label>
                </div>
                <p class="muted" style="font-size:0.76rem; margin-top:8px;">"Custom" uses the From/To dates. "Hour of day (avg)" shows per-clock-hour averages (00–23) across the selected days as a dashed line. <span class="info-i" data-tip="Viewer filter applies to viewer spending analysis and its charts.">!</span></p>
            </form>
        </div>

        <div class="stat-grid">
            <div class="stat-box">
                <div class="muted" style="font-size:0.82rem;">TOTAL COINS</div>
                <div class="stat-number" style="color:#eab308;">{{ summary.coins }} c</div>
            </div>
            <div class="stat-box">
                <div class="muted" style="font-size:0.82rem;">GIFTS</div>
                <div class="stat-number">{{ summary.gifts }}</div>
                <div class="muted" style="font-size:0.75rem;">{{ summary.gift_rows }} transactions</div>
            </div>
            <div class="stat-box">
                <div class="muted" style="font-size:0.82rem;">UNIQUE VIEWERS</div>
                <div class="stat-number" style="color:#22c55e;">{{ summary.viewers }}</div>
            </div>
            <div class="stat-box">
                <div class="muted" style="font-size:0.82rem;">ACTIVE HOSTS</div>
                <div class="stat-number">{{ summary.hosts }}</div>
            </div>
            <div class="stat-box">
                <div class="muted" style="font-size:0.82rem;">LIVE ACCOUNTS</div>
                <div class="stat-number">{{ summary.accounts }}</div>
            </div>
            <div class="stat-box">
                <div class="muted" style="font-size:0.82rem;">LIVE SESSIONS</div>
                <div class="stat-number">{{ session_summary.sessions }}</div>
                <div class="muted" style="font-size:0.75rem;">avg {{ session_summary.avg_duration // 60 }} min</div>
            </div>
            <div class="stat-box">
                <div class="muted" style="font-size:0.82rem;">LIVE DURATION</div>
                <div class="stat-number" style="color:#f472b6;">{{ fmt_duration(session_summary.duration) }}</div>
            </div>
        </div>

        <div class="card">
            <div class="card-header">
                <h2>📊 Metric Chart (Time)</h2>
                <div class="chart-toolbar">
                    <label>Metric
                        <select id="chart-metric">
                            <option value="coins">Coins</option>
                            <option value="gifts">Gift items</option>
                            <option value="gift_events">Gift transactions</option>
                            <option value="viewers">Unique viewers</option>
                            <option value="sessions">Live sessions</option>
                            <option value="active_accounts">Active accounts</option>
                            <option value="active_hosts">Active hosts</option>
                        </select>
                    </label>
                    <label>Format
                        <select id="chart-type">
                            <option value="bar">Bar</option>
                            <option value="line">Line</option>
                            <option value="area">Area</option>
                        </select>
                    </label>
                </div>
            </div>
            <div class="chart-wrap">
                <div id="chart-svg"></div>
            </div>
            <div class="table-scroll analytics-scroll" style="margin-top:12px;">
                <table>
                    <tr><th>Period</th><th>Coins</th><th>Gift items</th><th>Gift transactions</th><th>Unique viewers</th><th>Live sessions</th><th>Active accounts</th><th>Active hosts</th></tr>
                    {% for b in series %}
                    <tr>
                        <td><strong>{{ b.label }}</strong></td>
                        <td>{{ b.coins }} c</td>
                        <td>{{ b.gifts }}</td>
                        <td>{{ b.gift_events }}</td>
                        <td>{{ b.viewers }}</td>
                        <td>{{ b.sessions }}</td>
                        <td>{{ b.active_accounts }}</td>
                        <td>{{ b.active_hosts }}</td>
                    </tr>
                    {% else %}
                    <tr><td colspan="8" class="muted">No data in this range.</td></tr>
                    {% endfor %}
                </table>
            </div>
        </div>

        <div class="card">
            <div class="card-header">
                <h2>⏰ Rata-rata per Jam (Kecenderungan Jam Ramai/Sepi)</h2>
                <span class="info-i" data-tip="Profil rata-rata per jam (00–23) dari semua hari, mengikuti filter akun/host/viewer. Berguna untuk melihat jam ramai/sepi atau waktu aktif/pasif.">!</span>
            </div>
            <p class="muted" style="font-size:0.8rem; margin-bottom:10px;">Garis putus-putus menunjukkan rata-rata tiap jam (value jam 01 = rata-rata semua value jam 01, dst). Mengikuti filter akun/host/viewer.</p>
            <div class="chart-wrap">
                <div id="hourly-profile-chart"></div>
            </div>
        </div>

        <div class="card">
            <div class="card-header">
                <h2>🏆 Host Ranking</h2>
                <span class="info-i" data-tip="Click a host name to filter the whole page by that host.">!</span>
            </div>
            <div class="table-scroll analytics-scroll">
                <table>
                    <tr><th>#</th><th>Host</th><th>Coins</th><th>Share</th><th>Gifts</th><th>Viewers</th><th>Accounts</th><th>Sessions</th><th>Live duration</th></tr>
                    {% for h in host_rows %}
                    <tr>
                        <td>{{ loop.index }}</td>
                        <td>
                            <a href="{{ _link(preset='custom', host=h.name) }}" class="host-link">{{ h.name }}</a>
                            <div class="rank-bar"><span style="width: {{ (h.coins / host_max * 100) if host_max else 0 }}%;"></span></div>
                        </td>
                        <td><span class="badge" style="background:#ca8a04;">{{ h.coins }} c</span></td>
                        <td class="share-pill">{{ h.pct }}%</td>
                        <td>{{ h.gifts }}</td>
                        <td>{{ h.viewers }}</td>
                        <td>{{ h.accounts }}</td>
                        <td>{{ h.sessions }}</td>
                        <td>{{ h.duration }}</td>
                    </tr>
                    {% else %}
                    <tr><td colspan="9" class="muted">No host data in this range.</td></tr>
                    {% endfor %}
                </table>
            </div>
        </div>

        <div class="card">
            <div class="card-header">
                <h2>📡 Traffic &amp; Account Ranking</h2>
                <span class="info-i" data-tip="Coins, live sessions, duration, viewers, and host count per account.">!</span>
            </div>
            <div class="table-scroll analytics-scroll">
                <table>
                    <tr><th>#</th><th>TikTok Account</th><th>Coins</th><th>Share</th><th>Gifts</th><th>Viewers</th><th>Hosts</th><th>Sessions</th><th>Live duration</th></tr>
                    {% for a in account_rows %}
                    <tr>
                        <td>{{ loop.index }}</td>
                        <td>
                            <a href="{{ _link(preset='custom', account=a.name) }}" class="viewer-link">@{{ a.name }}</a>
                            <div class="rank-bar"><span style="width: {{ (a.coins / account_max * 100) if account_max else 0 }}%;"></span></div>
                        </td>
                        <td><span class="badge" style="background:#ca8a04;">{{ a.coins }} c</span></td>
                        <td class="share-pill">{{ a.pct }}%</td>
                        <td>{{ a.gifts }}</td>
                        <td>{{ a.viewers }}</td>
                        <td>{{ a.hosts }}</td>
                        <td>{{ a.sessions }}</td>
                        <td>{{ a.duration }}</td>
                    </tr>
                    {% else %}
                    <tr><td colspan="9" class="muted">No account data in this range.</td></tr>
                    {% endfor %}
                </table>
            </div>
        </div>

        <div class="card">
            <div class="card-header">
                <h2>📈 Frequency / Traffic (Time Chart)</h2>
                <span class="info-i" data-tip="X axis = time ({{ group_label }}). Shows account, host, and viewer activity over time.">!</span>
            </div>

            <div style="margin-bottom:18px;">
                <div class="card-header" style="margin-bottom:6px;">
                    <h3 style="margin:0;">Accounts (interactions / live sessions)</h3>
                    <div class="chart-toolbar" style="margin-bottom:0;">
                        <label>Metrik
                            <select class="freq-metric" data-target="freq-chart-account">
                                <option value="sessions" selected>Live sessions</option>
                                <option value="active_accounts">Active accounts</option>
                            </select>
                        </label>
                    </div>
                </div>
                <div class="chart-wrap"><div id="freq-chart-account" class="freq-chart" data-metric="sessions"></div></div>
            </div>

            <div style="margin-bottom:18px;">
                <div class="card-header" style="margin-bottom:6px;">
                    <h3 style="margin:0;">Hosts (engagement by name)</h3>
                    <div class="chart-toolbar" style="margin-bottom:0;">
                        <label>Metrik
                            <select id="host-eng-metric">
                                <option value="transactions" selected>Gift transactions</option>
                                <option value="coins">Coins (gifts)</option>
                                <option value="viewers">Unique gifters</option>
                            </select>
                        </label>
                    </div>
                </div>
                <div class="muted" style="font-size:0.78rem; margin-bottom:6px;">X axis: time ({{ group_label }}) · Each series = host. Select hosts to analyze:</div>
                <div id="host-select-controls" style="display:flex; flex-wrap:wrap; gap:6px; margin-bottom:8px;"></div>
                <div class="chart-wrap"><div id="freq-chart-host-multi"></div></div>
                <div id="host-freq-legend" class="muted" style="font-size:0.78rem; margin-top:6px;"></div>
            </div>

            <div>
                <div class="card-header" style="margin-bottom:6px;">
                    <h3 style="margin:0;">Viewers (activity)</h3>
                    <div class="chart-toolbar" style="margin-bottom:0;">
                        <label>Metrik
                            <select class="freq-metric" data-target="freq-chart-viewer">
                                <option value="viewers" selected>Unique viewers</option>
                                <option value="gift_events">Gift transactions</option>
                                <option value="gifts">Gift items</option>
                            </select>
                        </label>
                    </div>
                </div>
                <div class="chart-wrap"><div id="freq-chart-viewer" class="freq-chart" data-metric="viewers"></div></div>
            </div>

            <div class="form-grid" style="grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px; align-items: start; margin-top:16px;">
                <div>
                    <h3 style="margin-bottom:8px;">Top Accounts (session frequency)</h3>
                    <div class="table-scroll">
                        <table>
                            <tr><th>#</th><th>Account</th><th>Frequency</th><th>Duration</th></tr>
                            {% for a in freq_account_rows %}
                            <tr>
                                <td>{{ loop.index }}</td>
                                <td><a href="{{ _link(preset='custom', account=a.name) }}" class="viewer-link">@{{ a.name }}</a></td>
                                <td><span class="badge">{{ a.sessions }} sessions</span></td>
                                <td class="muted">{{ a.duration }}</td>
                            </tr>
                            {% else %}
                            <tr><td colspan="4" class="muted">No data.</td></tr>
                            {% endfor %}
                        </table>
                    </div>
                </div>
                <div>
                    <h3 style="margin-bottom:8px;">Top Hosts (appearance frequency)</h3>
                    <div class="table-scroll">
                        <table>
                            <tr><th>#</th><th>Host</th><th>Frekuensi</th><th>Durasi</th></tr>
                            {% for h in freq_host_rows %}
                            <tr>
                                <td>{{ loop.index }}</td>
                                <td><a href="{{ _link(preset='custom', host=h.name) }}" class="host-link">{{ h.name }}</a></td>
                                <td><span class="badge" style="background:#7c3aed;">{{ h.sessions }} sessions</span></td>
                                <td class="muted">{{ h.duration }}</td>
                            </tr>
                            {% else %}
                            <tr><td colspan="4" class="muted">No data.</td></tr>
                            {% endfor %}
                        </table>
                    </div>
                </div>
                <div>
                    <h3 style="margin-bottom:8px;">Top Viewers (gift frequency)</h3>
                    <div class="table-scroll">
                        <table>
                            <tr><th>#</th><th>Viewer</th><th>Frequency</th><th>Coins</th></tr>
                            {% for v in freq_viewer_rows %}
                            <tr>
                                <td>{{ loop.index }}</td>
                                <td><a href="{{ _link(preset='custom', viewer=v.key) }}" class="viewer-link">{{ v.name }}</a></td>
                                <td><span class="badge" style="background:#ca8a04;">{{ v.gifts }}x gifts</span></td>
                                <td class="muted">{{ v.coins }} c</td>
                            </tr>
                            {% else %}
                            <tr><td colspan="4" class="muted">No data.</td></tr>
                            {% endfor %}
                        </table>
                    </div>
                </div>
            </div>
        </div>

        <div class="card">
            <div class="card-header">
                <h2>💎 Viewer Ranking (Coins Spent)</h2>
                <span class="info-i" data-tip="Click a viewer name to analyze their spending per host.">!</span>
            </div>
            <div class="table-scroll analytics-scroll">
                <table>
                    <tr><th>#</th><th>Viewer</th><th>Coins</th><th>Share</th><th>Gifts</th><th>Hosts</th><th>Last gift</th></tr>
                    {% for v in viewer_rows %}
                    <tr>
                        <td>{{ loop.index }}</td>
                        <td>
                            <a href="{{ _link(preset='custom', viewer=v.key) }}" class="viewer-link">{{ v.name }}</a>
                            <span class="muted" style="font-size:0.75rem; display:block;">@{{ v.key }}</span>
                        </td>
                        <td><span class="badge" style="background:#ca8a04;">{{ v.coins }} c</span></td>
                        <td class="share-pill">{{ v.pct }}%</td>
                        <td>{{ v.gifts }}</td>
                        <td>{{ v.hosts }}</td>
                        <td class="muted">{{ v.last_at }}</td>
                    </tr>
                    {% else %}
                    <tr><td colspan="7" class="muted">No viewer data in this range.</td></tr>
                    {% endfor %}
                </table>
            </div>
        </div>

        <div class="card">
            <div class="card-header">
                <h2>🎯 Viewer Spending by Host{% if viewer_filter %} — @{{ viewer_filter }}{% endif %}</h2>
                <span class="info-i" data-tip="Coins spent on each host within this range.">!</span>
            </div>
            <div class="table-scroll analytics-scroll">
                <table>
                    <tr><th>#</th><th>Viewer</th><th>Host</th><th>Coins</th><th>Share</th><th>Gifts</th></tr>
                    {% for s in spend_rows %}
                    <tr>
                        <td>{{ loop.index }}</td>
                        <td><strong>{{ s.display }}</strong><span class="muted" style="font-size:0.75rem; display:block;">@{{ s.viewer }}</span></td>
                        <td><span class="badge" style="background:#7c3aed;">{{ s.host }}</span></td>
                        <td><span class="badge" style="background:#ca8a04;">{{ s.coins }} c</span></td>
                        <td class="share-pill">{{ s.pct }}%</td>
                        <td>{{ s.gifts }}</td>
                    </tr>
                    {% else %}
                    <tr><td colspan="6" class="muted">No viewer spending data in this range.</td></tr>
                    {% endfor %}
                </table>
            </div>
        </div>

        <div class="card">
            <div class="card-header">
                <h2>🎁 Top Gift Objects (Spent)</h2>
                <span class="info-i" data-tip="Gift objects ranked by total coins in this range. Sender = top sender for that object.">!</span>
            </div>
            <div class="table-scroll analytics-scroll">
                <table>
                    <tr><th>#</th><th>Object</th><th>Coin value</th><th>Count</th><th>Total coins</th><th>Top sender</th></tr>
                    {% for g in top_gift_items %}
                    <tr>
                        <td>{{ loop.index }}</td>
                        <td><strong>{{ g.name }}</strong></td>
                        <td><span class="badge" style="background:#ca8a04;">{{ g.unit_coins }} c</span></td>
                        <td>{{ g.count }}</td>
                        <td><span class="badge" style="background:#0e7490;">{{ g.coins }} c</span></td>
                        <td>{{ g.sender }}</td>
                    </tr>
                    {% else %}
                    <tr><td colspan="6" class="muted">No gift object data in this range.</td></tr>
                    {% endfor %}
                </table>
            </div>
        </div>

        AUTO_REFRESH_JS_PLACEHOLDER
        <script>
        var CHART_DATA = {{ chart_payload|tojson }};
        var HOURLY_BASELINE = {{ (hourly_baseline_payload|default({}, true))|tojson }};
        var HOURLY_PROFILE = {{ (hourly_profile_payload|default({}, true))|tojson }};
        var GROUP_BY = {{ chart_group|tojson }};
        var HOST_ENGAGEMENT = {{ (host_engagement_series|default({"labels": [], "keys": [], "hosts": []}, true))|tojson }};

        function fmtNum(n) {
            var num = Number(n || 0);
            if (!isFinite(num)) num = 0;
            if (Math.abs(num - Math.round(num)) < 1e-9) {
                return Math.round(num).toLocaleString('id-ID');
            }
            return num.toLocaleString('id-ID', { minimumFractionDigits: 0, maximumFractionDigits: 2 });
        }
        function niceCeil(v) {
            if (!v || v <= 0) return 1;
            var exp = Math.pow(10, Math.floor(Math.log10(v)));
            var f = v / exp;
            var nf = f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10;
            return nf * exp;
        }
        function escHtml(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
        function yAxisUnit(metric) {
            var units = {
                coins: 'coins',
                gifts: 'gifts',
                gift_events: 'transactions',
                viewers: 'viewers',
                sessions: 'sessions',
                active_accounts: 'accounts',
                active_hosts: 'hosts',
                transactions: 'transactions'
            };
            return units[metric] || '';
        }
        function avgPeriodLabel() {
            if (GROUP_BY === 'hour') return '/hour';
            if (GROUP_BY === 'week') return '/week';
            if (GROUP_BY === 'month') return '/month';
            return '/day';
        }
        function getBaselineValues(metric) {
            if (GROUP_BY !== 'hour' || !HOURLY_BASELINE) return null;
            var vals = HOURLY_BASELINE[metric];
            if (!vals || !vals.length) return null;
            return vals;
        }

        function renderChart(containerId, metric, chartType) {
            var wrap = document.getElementById(containerId);
            if (!wrap) return;
            var labels = CHART_DATA.labels || [];
            var values = (CHART_DATA[metric] || []).slice();
            if (!labels.length) {
                wrap.innerHTML = '<div class="muted" style="padding:32px;text-align:center;">No data for this filter (' + escHtml(yAxisUnit(metric)) + ').</div>';
                return;
            }
            var n = values.length;
            var type = chartType || 'line';
            var width = Math.max(320, wrap.clientWidth || 800);
            var height = (containerId === 'chart-svg') ? 300 : 240;
            var pad = { l: 58, r: 18, t: 22, b: 62 };
            var pw = width - pad.l - pad.r;
            var ph = height - pad.t - pad.b;
            var slot = pw / n;

            var baselineVals = getBaselineValues(metric);
            if (baselineVals && baselineVals.length !== n) baselineVals = null;

            var maxV = 0;
            for (var mi = 0; mi < n; mi++) { if ((values[mi] || 0) > maxV) maxV = values[mi] || 0; }
            if (baselineVals) {
                for (var bi = 0; bi < baselineVals.length; bi++) { if ((baselineVals[bi] || 0) > maxV) maxV = baselineVals[bi] || 0; }
            }
            var top = niceCeil(maxV);
            var unit = yAxisUnit(metric);
            var avgSum = 0;
            for (var ai = 0; ai < n; ai++) avgSum += (values[ai] || 0);
            var avg = n ? avgSum / n : 0;

            function yOf(v) { return pad.t + ph - ph * ((v || 0) / top); }
            function xOf(i) { return pad.l + slot * (i + 0.5); }

            var gradId = 'grad-' + containerId;
            var parts = [];
            parts.push('<svg viewBox="0 0 ' + width + ' ' + height + '" width="100%" height="' + height + '" role="img">');
            parts.push('<defs><linearGradient id="' + gradId + '" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#38bdf8" stop-opacity="0.40"/><stop offset="100%" stop-color="#38bdf8" stop-opacity="0.02"/></linearGradient></defs>');
            for (var t = 0; t <= 4; t++) {
                var yy = pad.t + ph - (ph * t / 4);
                var val = top * t / 4;
                parts.push('<line x1="' + pad.l + '" y1="' + yy + '" x2="' + (pad.l + pw) + '" y2="' + yy + '" stroke="#1e293b" stroke-width="1"/>');
                parts.push('<text x="' + (pad.l - 8) + '" y="' + (yy + 4) + '" text-anchor="end" fill="#64748b" font-size="10">' + fmtNum(val) + '</text>');
            }
            if (unit) parts.push('<text x="' + (pad.l - 8) + '" y="' + (pad.t - 6) + '" text-anchor="end" fill="#94a3b8" font-size="9" font-style="italic">' + escHtml(unit) + '</text>');

            var drawType = type;
            if (drawType === 'bar') {
                var bw = Math.max(2, Math.min(44, slot * 0.62));
                for (var i = 0; i < n; i++) {
                    var bh = ph * ((values[i] || 0) / top);
                    var bx = pad.l + slot * i + (slot - bw) / 2;
                    var by = pad.t + ph - bh;
                    parts.push('<rect x="' + bx + '" y="' + by + '" width="' + bw + '" height="' + Math.max(0, bh) + '" rx="3" fill="#38bdf8"><title>' + escHtml(labels[i]) + ': ' + fmtNum(values[i]) + '</title></rect>');
                }
            } else {
                var pts = [];
                for (var j = 0; j < n; j++) pts.push([xOf(j), yOf(values[j] || 0)]);
                if (drawType === 'area') {
                    var area = 'M' + pts[0][0] + ',' + (pad.t + ph) + ' L' + pts.map(function (p) { return p[0] + ',' + p[1]; }).join(' L') + ' L' + pts[n - 1][0] + ',' + (pad.t + ph) + ' Z';
                    parts.push('<path d="' + area + '" fill="url(#' + gradId + ')" stroke="none"/>');
                }
                parts.push('<polyline fill="none" stroke="#38bdf8" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round" points="' + pts.map(function (p) { return p[0] + ',' + p[1]; }).join(' ') + '"/>');
                for (var k = 0; k < n; k++) {
                    parts.push('<circle cx="' + pts[k][0] + '" cy="' + pts[k][1] + '" r="3.2" fill="#0b1220" stroke="#38bdf8" stroke-width="2"><title>' + escHtml(labels[k]) + ': ' + fmtNum(values[k]) + '</title></circle>');
                }
            }

            // Daily/hourly baseline: average per clock hour across all days (dashed, dynamic).
            if (baselineVals) {
                var bpts = [];
                for (var bj = 0; bj < n; bj++) bpts.push([xOf(bj), yOf(baselineVals[bj] || 0)]);
                parts.push('<polyline fill="none" stroke="#f59e0b" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" stroke-dasharray="7 5" points="' + bpts.map(function (p) { return p[0] + ',' + p[1]; }).join(' ') + '"/>');
                for (var bk = 0; bk < n; bk++) {
                    parts.push('<circle cx="' + bpts[bk][0] + '" cy="' + bpts[bk][1] + '" r="2.8" fill="#0b1220" stroke="#f59e0b" stroke-width="1.8"><title>' + escHtml(labels[bk]) + ' (rata-rata harian): ' + fmtNum(baselineVals[bk] || 0) + '</title></circle>');
                }
                parts.push('<text x="' + (pad.l + pw - 4) + '" y="' + (pad.t + 12) + '" text-anchor="end" fill="#fbbf24" font-size="10">- - Rata-rata harian per jam</text>');
            } else if (avg > 0 && GROUP_BY !== 'hour') {
                var yAvg = yOf(avg);
                parts.push('<line x1="' + pad.l + '" y1="' + yAvg + '" x2="' + (pad.l + pw) + '" y2="' + yAvg + '" stroke="#f59e0b" stroke-width="1.5" stroke-dasharray="6 4"/>');
                parts.push('<text x="' + (pad.l + pw - 4) + '" y="' + (yAvg - 5) + '" text-anchor="end" fill="#fbbf24" font-size="10">Avg: ' + fmtNum(avg) + escHtml(avgPeriodLabel()) + '</text>');
            }

            var step = Math.max(1, Math.ceil(n / 12));
            for (var x = 0; x < n; x += step) {
                var cx = pad.l + slot * (x + 0.5);
                parts.push('<text x="' + cx + '" y="' + (pad.t + ph + 18) + '" text-anchor="end" fill="#94a3b8" font-size="10" transform="rotate(-28 ' + cx + ' ' + (pad.t + ph + 18) + ')">' + escHtml(labels[x]) + '</text>');
            }
            parts.push('</svg>');
            wrap.innerHTML = parts.join('');
        }

        var hostEngSelected = null;
        var hostEngColors = ['#38bdf8','#f472b6','#34d399','#f59e0b','#a78bfa','#fb7185','#22d3ee','#facc15','#60a5fa','#4ade80','#f97316','#e879f9'];

        function hostEngMetricLabel(metric) {
            if (metric === 'coins') return 'Coins';
            if (metric === 'viewers') return 'Unique gifters';
            return 'Gift transactions';
        }
        function hostEngTotal(host, metric) {
            if (metric === 'coins') return host.total_coins || 0;
            if (metric === 'viewers') return host.total_viewers || 0;
            return host.total_transactions || 0;
        }
        function hostEngValues(host, metric) {
            if (metric === 'coins') return host.coins || [];
            if (metric === 'viewers') return host.viewers || [];
            return host.transactions || [];
        }

        function renderHostSelector() {
            var wrap = document.getElementById('host-select-controls');
            if (!wrap) return;
            var hosts = (HOST_ENGAGEMENT && HOST_ENGAGEMENT.hosts) || [];
            if (!hosts.length) { wrap.innerHTML = '<span class="muted">No host data.</span>'; return; }
            if (!hostEngSelected) {
                hostEngSelected = {};
                for (var i = 0; i < hosts.length; i++) hostEngSelected[hosts[i].key] = true;
            }
            var metricSel = document.getElementById('host-eng-metric');
            var metric = metricSel ? metricSel.value : 'transactions';
            var html = '';
            for (var j = 0; j < hosts.length; j++) {
                var h = hosts[j];
                var checked = hostEngSelected[h.key] ? ' checked' : '';
                var color = hostEngColors[j % hostEngColors.length];
                html += '<label style="display:inline-flex;align-items:center;gap:6px;padding:4px 8px;border:1px solid #334155;border-radius:999px;background:#0b1220;cursor:pointer;font-size:0.76rem;flex-direction:row;">'
                    + '<input type="checkbox" class="host-eng-pick" data-key="' + escHtml(h.key) + '"' + checked + ' style="width:auto;margin:0;">'
                    + '<span style="width:10px;height:10px;border-radius:50%;background:' + color + ';display:inline-block;"></span>'
                    + '<span style="color:#e2e8f0;">' + escHtml(h.name) + '</span>'
                    + '<span class="muted">(' + fmtNum(hostEngTotal(h, metric)) + ')</span>'
                    + '</label>';
            }
            wrap.innerHTML = html;
            // Delegasi event: tetap bekerja walau isi selector di-render ulang.
            wrap.onchange = function (ev) {
                var t = ev && ev.target;
                if (!t || !t.getAttribute) return;
                var key = t.getAttribute('data-key');
                if (key === null) return;
                hostEngSelected[key] = !!t.checked;
                drawHostFreq();
            };
        }

        function renderHostFrequencyChart() {
            var wrap = document.getElementById('freq-chart-host-multi');
            var legend = document.getElementById('host-freq-legend');
            if (!wrap) return;
            var labels = (HOST_ENGAGEMENT && HOST_ENGAGEMENT.labels) || [];
            var allHosts = (HOST_ENGAGEMENT && HOST_ENGAGEMENT.hosts) || [];
            if (!labels.length || !allHosts.length) {
                wrap.innerHTML = '<div class="muted" style="padding:32px;text-align:center;">No host data for this filter.</div>';
                if (legend) legend.innerHTML = '';
                return;
            }
            if (!hostEngSelected) {
                hostEngSelected = {};
                for (var si = 0; si < allHosts.length; si++) hostEngSelected[allHosts[si].key] = true;
            }
            // Samakan state dengan checkbox yang terlihat (sumber kebenaran UI).
            var pickInputs = document.querySelectorAll('#host-select-controls .host-eng-pick');
            if (pickInputs.length) {
                hostEngSelected = {};
                for (var pi = 0; pi < pickInputs.length; pi++) {
                    var pkey = pickInputs[pi].getAttribute('data-key');
                    if (pkey !== null) hostEngSelected[pkey] = !!pickInputs[pi].checked;
                }
            }
            var metricSel = document.getElementById('host-eng-metric');
            var metric = metricSel ? metricSel.value : 'transactions';
            var metricLabel = hostEngMetricLabel(metric);

            var hosts = [];
            for (var hi0 = 0; hi0 < allHosts.length; hi0++) {
                if (hostEngSelected[allHosts[hi0].key]) hosts.push({ host: allHosts[hi0], idx: hi0 });
            }
            if (!hosts.length) {
                wrap.innerHTML = '<div class="muted" style="padding:32px;text-align:center;">Select at least one host to display.</div>';
                if (legend) legend.innerHTML = '';
                return;
            }

            var n = labels.length;
            var width = Math.max(320, wrap.clientWidth || 800);
            var height = 280;
            var pad = { l: 58, r: 18, t: 22, b: 62 };
            var pw = width - pad.l - pad.r;
            var ph = height - pad.t - pad.b;
            var slot = pw / n;

            var baselineKey = (metric === 'coins') ? 'coins' : (metric === 'viewers' ? 'viewers' : 'gift_events');
            var baselineVals = getBaselineValues(baselineKey);
            if (baselineVals && baselineVals.length !== n) baselineVals = null;

            var maxV = 0, totals = [], avgSum = 0;
            for (var ti = 0; ti < n; ti++) {
                var tsum = 0;
                for (var th = 0; th < hosts.length; th++) {
                    var sv = hostEngValues(hosts[th].host, metric)[ti] || 0;
                    tsum += sv;
                    if (sv > maxV) maxV = sv;
                }
                totals.push(tsum);
                avgSum += tsum;
                if (tsum > maxV) maxV = tsum;
            }
            if (baselineVals) {
                for (var bi = 0; bi < baselineVals.length; bi++) { if ((baselineVals[bi] || 0) > maxV) maxV = baselineVals[bi] || 0; }
            }
            var top = niceCeil(maxV);
            var unit = yAxisUnit(metric);
            var avg = n ? avgSum / n : 0;
            function yOf(v) { return pad.t + ph - ph * ((v || 0) / top); }
            function xOf(i) { return pad.l + slot * (i + 0.5); }

            var parts = [];
            parts.push('<svg viewBox="0 0 ' + width + ' ' + height + '" width="100%" height="' + height + '" role="img">');
            for (var t = 0; t <= 4; t++) {
                var yy = pad.t + ph - (ph * t / 4);
                var val = top * t / 4;
                parts.push('<line x1="' + pad.l + '" y1="' + yy + '" x2="' + (pad.l + pw) + '" y2="' + yy + '" stroke="#1e293b" stroke-width="1"/>');
                parts.push('<text x="' + (pad.l - 8) + '" y="' + (yy + 4) + '" text-anchor="end" fill="#64748b" font-size="10">' + fmtNum(val) + '</text>');
            }
            if (unit) parts.push('<text x="' + (pad.l - 8) + '" y="' + (pad.t - 6) + '" text-anchor="end" fill="#94a3b8" font-size="9" font-style="italic">' + escHtml(unit) + '</text>');

            // Baseline (overall daily average per clock hour) for this metric in harian/hourly mode.
            if (baselineVals) {
                var bpts = [];
                for (var bj = 0; bj < n; bj++) bpts.push([xOf(bj), yOf(baselineVals[bj] || 0)]);
                parts.push('<polyline fill="none" stroke="#f59e0b" stroke-width="2.1" stroke-linejoin="round" stroke-linecap="round" stroke-dasharray="7 5" points="' + bpts.map(function (p) { return p[0] + ',' + p[1]; }).join(' ') + '"/>');
                for (var bk = 0; bk < n; bk++) {
                    parts.push('<circle cx="' + bpts[bk][0] + '" cy="' + bpts[bk][1] + '" r="2.6" fill="#0b1220" stroke="#f59e0b" stroke-width="1.6"><title>Rata-rata harian · ' + escHtml(labels[bk]) + ': ' + fmtNum(baselineVals[bk] || 0) + ' ' + escHtml(metricLabel.toLowerCase()) + '</title></circle>');
                }
                parts.push('<text x="' + (pad.l + pw - 4) + '" y="' + (pad.t + 12) + '" text-anchor="end" fill="#fbbf24" font-size="10">- - Rata-rata harian per jam</text>');
            }

            for (var s = 0; s < hosts.length; s++) {
                var item = hosts[s];
                var series = item.host;
                var color = hostEngColors[item.idx % hostEngColors.length];
                var valsS = hostEngValues(series, metric);
                var pts = [];
                for (var j = 0; j < n; j++) pts.push([xOf(j), yOf(valsS[j] || 0)]);
                parts.push('<polyline fill="none" stroke="' + color + '" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round" points="' + pts.map(function (p) { return p[0] + ',' + p[1]; }).join(' ') + '"/>');
                for (var k = 0; k < n; k++) {
                    parts.push('<circle cx="' + pts[k][0] + '" cy="' + pts[k][1] + '" r="3" fill="#0b1220" stroke="' + color + '" stroke-width="2"><title>' + escHtml(series.name) + ' · ' + escHtml(labels[k]) + ': ' + fmtNum(valsS[k] || 0) + ' ' + escHtml(metricLabel.toLowerCase()) + '</title></circle>');
                }
            }

            if (!baselineVals && avg > 0 && GROUP_BY !== 'hour') {
                var yAvg = yOf(avg);
                parts.push('<line x1="' + pad.l + '" y1="' + yAvg + '" x2="' + (pad.l + pw) + '" y2="' + yAvg + '" stroke="#f59e0b" stroke-width="1.5" stroke-dasharray="6 4"/>');
                parts.push('<text x="' + (pad.l + pw - 4) + '" y="' + (yAvg - 5) + '" text-anchor="end" fill="#fbbf24" font-size="10">Avg: ' + fmtNum(avg) + escHtml(avgPeriodLabel()) + '</text>');
            }

            var step = Math.max(1, Math.ceil(n / 12));
            for (var x = 0; x < n; x += step) {
                var cx = pad.l + slot * (x + 0.5);
                parts.push('<text x="' + cx + '" y="' + (pad.t + ph + 18) + '" text-anchor="end" fill="#94a3b8" font-size="10" transform="rotate(-28 ' + cx + ' ' + (pad.t + ph + 18) + ')">' + escHtml(labels[x]) + '</text>');
            }
            parts.push('</svg>');
            wrap.innerHTML = parts.join('');

            if (legend) {
                var items = hosts.map(function (item) {
                    var series = item.host;
                    var color = hostEngColors[item.idx % hostEngColors.length];
                    return '<span style="display:inline-flex;align-items:center;gap:6px;margin:2px 10px 2px 0;">'
                        + '<span style="width:12px;height:3px;border-radius:2px;background:' + color + ';display:inline-block;"></span>'
                        + '<strong style="color:#e2e8f0;">' + escHtml(series.name) + '</strong>'
                        + '<span>(' + fmtNum(hostEngTotal(series, metric)) + ' ' + escHtml(metricLabel.toLowerCase()) + ')</span></span>';
                }).join('');
                if (baselineVals) {
                    items = '<span style="display:inline-flex;align-items:center;gap:6px;margin:2px 10px 2px 0;">'
                        + '<span style="width:12px;height:0;border-top:2px dashed #f59e0b;display:inline-block;"></span>'
                        + '<strong style="color:#fbbf24;">Rata-rata harian per jam</strong></span>' + items;
                }
                legend.innerHTML = items;
            }
        }
        function drawHostFreq() {
            renderHostFrequencyChart();
        }

        (function () {
            var mainMetric = {{ metric|tojson }};
            var mainType = {{ chart_type|tojson }};
            var metricSelect = document.getElementById('chart-metric');
            var typeSelect = document.getElementById('chart-type');

            function renderHourlyProfile(metric) {
                var wrap = document.getElementById('hourly-profile-chart');
                if (!wrap) return;
                var labels = (HOURLY_PROFILE && HOURLY_PROFILE.labels) || [];
                var values = ((HOURLY_PROFILE && HOURLY_PROFILE[metric]) || []).slice();
                if (!labels.length || !values.length) {
                    wrap.innerHTML = '<div class="muted" style="padding:24px;text-align:center;">No hourly profile data for this filter.</div>';
                    return;
                }
                var n = values.length;
                var width = Math.max(320, wrap.clientWidth || 800);
                var height = 260;
                var pad = { l: 58, r: 18, t: 22, b: 62 };
                var pw = width - pad.l - pad.r;
                var ph = height - pad.t - pad.b;
                var slot = pw / n;
                var maxV = 0;
                for (var i = 0; i < n; i++) { if ((values[i] || 0) > maxV) maxV = values[i] || 0; }
                var top = niceCeil(maxV);
                var unit = yAxisUnit(metric);
                function yOf(v) { return pad.t + ph - ph * ((v || 0) / top); }
                function xOf(i) { return pad.l + slot * (i + 0.5); }
                var parts = [];
                parts.push('<svg viewBox="0 0 ' + width + ' ' + height + '" width="100%" height="' + height + '" role="img">');
                for (var t = 0; t <= 4; t++) {
                    var yy = pad.t + ph - (ph * t / 4);
                    var val = top * t / 4;
                    parts.push('<line x1="' + pad.l + '" y1="' + yy + '" x2="' + (pad.l + pw) + '" y2="' + yy + '" stroke="#1e293b" stroke-width="1"/>');
                    parts.push('<text x="' + (pad.l - 8) + '" y="' + (yy + 4) + '" text-anchor="end" fill="#64748b" font-size="10">' + fmtNum(val) + '</text>');
                }
                if (unit) parts.push('<text x="' + (pad.l - 8) + '" y="' + (pad.t - 6) + '" text-anchor="end" fill="#94a3b8" font-size="9" font-style="italic">' + escHtml(unit) + '</text>');
                var pts = [];
                for (var j = 0; j < n; j++) pts.push([xOf(j), yOf(values[j] || 0)]);
                parts.push('<polyline fill="none" stroke="#f59e0b" stroke-width="2.6" stroke-linejoin="round" stroke-linecap="round" stroke-dasharray="7 5" points="' + pts.map(function (p) { return p[0] + ',' + p[1]; }).join(' ') + '"/>');
                for (var k = 0; k < n; k++) {
                    parts.push('<circle cx="' + pts[k][0] + '" cy="' + pts[k][1] + '" r="3" fill="#0b1220" stroke="#f59e0b" stroke-width="2"><title>' + escHtml(labels[k]) + ' (rata-rata): ' + fmtNum(values[k] || 0) + '</title></circle>');
                }
                parts.push('<text x="' + (pad.l + pw - 4) + '" y="' + (pad.t + 12) + '" text-anchor="end" fill="#fbbf24" font-size="10">- - Rata-rata per jam (semua hari)</text>');
                var step = Math.max(1, Math.ceil(n / 12));
                for (var x = 0; x < n; x += step) {
                    var cx = pad.l + slot * (x + 0.5);
                    parts.push('<text x="' + cx + '" y="' + (pad.t + ph + 18) + '" text-anchor="end" fill="#94a3b8" font-size="10" transform="rotate(-28 ' + cx + ' ' + (pad.t + ph + 18) + ')">' + escHtml(labels[x]) + '</text>');
                }
                parts.push('</svg>');
                wrap.innerHTML = parts.join('');
            }
            function drawMain() { renderChart('chart-svg', mainMetric, mainType); renderHourlyProfile(mainMetric); }
            if (metricSelect) { metricSelect.value = mainMetric; metricSelect.addEventListener('change', function () { mainMetric = this.value; drawMain(); }); }
            if (typeSelect) { typeSelect.value = mainType; typeSelect.addEventListener('change', function () { mainType = this.value; drawMain(); }); }

            function drawFreq() {
                var charts = document.querySelectorAll('.freq-chart');
                for (var i = 0; i < charts.length; i++) {
                    var el = charts[i];
                    var m = el.getAttribute('data-metric') || 'sessions';
                    renderChart(el.id, m, 'line');
                }
                drawHostFreq();
            }

            var metricSelects = document.querySelectorAll('.freq-metric');
            for (var i = 0; i < metricSelects.length; i++) {
                metricSelects[i].addEventListener('change', function () {
                    var target = document.getElementById(this.getAttribute('data-target'));
                    if (target) { target.setAttribute('data-metric', this.value); renderChart(target.id, this.value, 'line'); }
                });
            }
            var hostMetricSel = document.getElementById('host-eng-metric');
            if (hostMetricSel) hostMetricSel.addEventListener('change', function () { renderHostSelector(); drawHostFreq(); });
            renderHostSelector();

            function drawAll() { drawMain(); drawFreq(); }
            window.addEventListener('resize', function () { drawAll(); });
            drawAll();
        })();

        function applyPreset(value) {
            var form = document.getElementById('analytics-form');
            var select = document.getElementById('preset-select');
            if (!form || !select) return;
            select.value = value;
            form.submit();
        }
        </script>
    </body>
    </html>
    """.replace("BASE_CSS_PLACEHOLDER", BASE_CSS).replace("NAV_HTML_PLACEHOLDER", NAV_HTML).replace("AUTO_REFRESH_JS_PLACEHOLDER", AUTO_REFRESH_JS)

    return render_template_string(
        html,
        summary=summary,
        session_summary=session_summary,
        series=series,
        host_rows=host_rows,
        account_rows=account_rows,
        viewer_rows=viewer_rows,
        spend_rows=spend_rows,
        freq_account_rows=freq_account_rows,
        freq_host_rows=freq_host_rows,
        freq_viewer_rows=freq_viewer_rows,
        host_engagement_series=host_engagement_series or {'labels': [], 'keys': [], 'hosts': []},
        chart_payload=chart_payload,
        hourly_baseline_payload=hourly_baseline_payload,
        hourly_profile_payload=hourly_profile_payload,
        start_str=start_str,
        end_str=end_str,
        days=days,
        preset=preset,
        presets=ANALYTICS_PRESETS,
        group_by=group_by,
        chart_group=chart_group,
        group_label=group_label,
        host_filter=host_filter,
        account_filter=account_filter,
        viewer_filter=viewer_filter,
        host_options=host_options,
        account_options=account_options,
        top_gift_items=top_gift_items,
        analysis_subject=analysis_subject,
        analysis_subject_type=analysis_subject_type,
        host_max=host_max,
        account_max=account_max,
        metric=metric,
        chart_type=chart_type,
        fmt_duration=_fmt_duration,
        _link=_link,
    )

