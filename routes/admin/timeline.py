"""Live timeline page and data API."""

from . import admin_bp
from .common import (
    AUTO_REFRESH_JS,
    BASE_CSS,
    NAV_HTML,
    datetime,
    get_timeline_data,
    jsonify,
    pytz,
    render_template_string,
    request,
)


# ----------------------------- Live Timeline -----------------------------


def _timeline_today_wib() -> str:
    wib = pytz.timezone("Asia/Jakarta")
    return datetime.now(wib).strftime("%Y-%m-%d")


def _parse_date_arg(value, default):
    raw = str(value or "")[:10].strip()
    if not raw:
        return default, False
    try:
        parsed = datetime.strptime(raw, "%Y-%m-%d").strftime("%Y-%m-%d")
        return parsed, (parsed != raw)
    except Exception:
        return default, True


@admin_bp.route('/timeline/data', methods=['GET'])
def timeline_data():
    today = _timeline_today_wib()
    raw_mode = (request.args.get("mode") or "day").strip().lower()
    mode = raw_mode if raw_mode in ("day", "week", "month", "custom") else "day"
    mode_adjusted = raw_mode not in ("", "day", "week", "month", "custom")
    date_str, date_adj = _parse_date_arg(request.args.get("date"), today)
    start, start_adj = _parse_date_arg(request.args.get("start"), date_str)
    end, end_adj = _parse_date_arg(request.args.get("end"), start)
    try:
        data = get_timeline_data(date_str=date_str, mode=mode, start=start, end=end)
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    adjusted = bool(mode_adjusted or date_adj or start_adj or end_adj)
    if isinstance(data, dict):
        data["input_adjusted"] = adjusted
    return jsonify(data)


@admin_bp.route('/timeline', methods=['GET'])
def view_timeline():
    today = _timeline_today_wib()
    mode = (request.args.get("mode") or "day").strip().lower()
    if mode not in ("day", "week", "month", "custom"):
        mode = "day"
    date_str, _ = _parse_date_arg(request.args.get("date"), today)
    start, _ = _parse_date_arg(request.args.get("start"), date_str)
    end, _ = _parse_date_arg(request.args.get("end"), start)

    html = r"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Live Timeline</title>
        <style>BASE_CSS_PLACEHOLDER</style>
        <style>
            .tl-controls { display: flex; flex-wrap: wrap; gap: 8px; align-items: stretch; margin-bottom: 10px; }
            .tl-controls .group { display: inline-flex; align-items: center; gap: 6px; flex-wrap: nowrap; background: #0b1220; border: 1px solid #334155; border-radius: 10px; padding: 5px 8px; }
            .tl-controls .group.grow { flex: 1 1 300px; }
            .tl-controls label { font-size: 0.7rem; color: #94a3b8; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; white-space: nowrap; }
            .tl-controls input[type="date"], .tl-controls select { min-width: 0; width: auto; flex: 0 1 150px; padding: 6px 8px; font-size: 0.8rem; background: #111827; }
            .tl-controls input[type="date"] { flex: 1 1 130px; }
            .tl-btn { padding: 6px 10px; font-size: 0.78rem; border-radius: 8px; width: auto; }
            .tl-btn.icon { padding: 6px 9px; min-width: 32px; text-align: center; }
            .tl-legend-box { margin: 2px 0 10px; }
            .tl-legend-box > summary { cursor: pointer; color: #7dd3fc; font-size: 0.78rem; font-weight: 600; list-style: none; padding: 4px 0; }
            .tl-legend-box > summary::-webkit-details-marker { display: none; }
            .tl-legend-box > summary::before { content: '▸ '; }
            .tl-legend-box[open] > summary::before { content: '▾ '; }
            .tl-legend { color: #94a3b8; font-size: 0.78rem; margin: 4px 0 6px; line-height: 1.4; }
            .tl-wrap { position: relative; border: 1px solid #334155; border-radius: 10px; background: #0b1220; overflow: auto; height: 58vh; min-height: 320px; max-height: 560px; cursor: grab; }
            .tl-inner { position: relative; min-width: 900px; }
            .tl-header { position: sticky; top: 0; z-index: 5; display: flex; background: #0f172a; border-bottom: 1px solid #334155; }
            .tl-corner { position: sticky; left: 0; z-index: 6; width: 200px; min-width: 200px; padding: 8px 10px; font-weight: 700; color: #7dd3fc; background: #0f172a; border-right: 1px solid #334155; font-size: 0.82rem; }
            .tl-hours { position: relative; height: 40px; flex: 1; }
            .tl-hour-mark { position: absolute; top: 0; bottom: 0; border-left: 1px solid #1e293b; font-size: 0.68rem; color: #64748b; padding: 8px 0 0 3px; white-space: nowrap; }
            .tl-body { position: relative; }
            .tl-row { display: flex; border-bottom: 1px solid #1e293b; min-height: 22px; }
            .tl-row.group-row { background: rgba(2,132,199,0.08); }
            .tl-label { position: sticky; left: 0; z-index: 4; width: 200px; min-width: 200px; padding: 2px 10px; background: #0b1220; border-right: 1px solid #334155; display: flex; flex-direction: column; justify-content: center; gap: 0; overflow: hidden; font-size: 0.78rem; line-height: 1.12; }
            .tl-label > div { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
            .tl-row.group-row .tl-label { background: #0f172a; font-weight: 700; color: #e2e8f0; }
            .tl-row.group-row .tl-label > div:first-child { color: #bae6fd; }
            .tl-label .sub { font-size: 0.63rem; color: #94a3b8; font-weight: 500; }
            .tl-track { position: relative; flex: 1; min-height: 24px; }
            .tl-gridline { position: absolute; top: 0; bottom: 0; border-left: 1px solid #111827; }
            .tl-gridline.major { border-left-color: #1e293b; }
            .tl-gridline.day { border-left-color: #334155; border-left-width: 2px; }
            .tl-bar { position: absolute; top: 2px; height: calc(100% - 4px); min-width: 2px; border-radius: 5px; background: linear-gradient(90deg, #0284c7, #38bdf8); border: 1px solid rgba(125,211,252,0.35); cursor: pointer; overflow: hidden; }
            .tl-bar.merged { background: linear-gradient(90deg, #0f766e, #2dd4bf); border-color: rgba(94,234,212,0.35); }
            .tl-bar:hover { filter: brightness(1.15); box-shadow: 0 0 0 1px rgba(125,211,252,0.5); }
            .tl-bar .txt { font-size: 0.66rem; color: #e0f2fe; padding: 1px 4px; white-space: nowrap; text-overflow: ellipsis; overflow: hidden; line-height: 1.15; }
            .tl-now { position: absolute; top: 0; bottom: 0; width: 2px; background: #ef4444; z-index: 3; pointer-events: none; }
            .tl-now::before { content: 'now'; position: absolute; top: -2px; left: 4px; font-size: 0.65rem; color: #fca5a5; background: rgba(127,29,29,0.7); padding: 1px 4px; border-radius: 4px; }
            .tl-empty { padding: 24px; text-align: center; color: #64748b; font-style: italic; }
            .tl-detail { position: fixed; right: 18px; bottom: 18px; width: min(440px, calc(100vw - 36px)); max-height: 72vh; overflow: auto; background: #111827; border: 1px solid #334155; border-radius: 12px; box-shadow: 0 16px 40px rgba(0,0,0,0.45); padding: 14px 16px; z-index: 50; display: none; }
            .tl-detail h3 { margin-bottom: 8px; color: #7dd3fc; font-size: 1rem; }
            .tl-detail .close { float: right; background: #334155; border: none; color: #e2e8f0; width: 28px; height: 28px; border-radius: 6px; cursor: pointer; font-size: 16px; line-height: 1; }
            .tl-detail table { min-width: 0; width: 100%; }
            .tl-detail th, .tl-detail td { white-space: normal; font-size: 0.82rem; padding: 6px 8px; vertical-align: top; }
            .period-badge { display: inline-block; margin-left: 8px; font-size: 0.78rem; color: #94a3b8; font-weight: 500; }
            .period-badge.clickable { cursor: pointer; border-bottom: 1px dotted #7dd3fc; color: #7dd3fc; }
            .period-badge.clickable:hover, .period-badge.clickable:focus-visible { color: #bae6fd; border-bottom-color: #bae6fd; }
            @media (max-width: 760px) {
              .tl-controls { gap: 6px; }
              .tl-controls .group { flex: 1 1 100%; }
              .tl-controls .group.half { flex: 1 1 calc(50% - 3px); justify-content: space-between; }
              .tl-controls .group.grow { flex: 1 1 100%; }
              .tl-corner, .tl-label { width: 118px; min-width: 118px; }
              .tl-corner { padding: 8px 8px; font-size: 0.78rem; }
              .tl-label { padding: 2px 7px; }
              .tl-inner { min-width: 100%; }
              .tl-legend { font-size: 0.74rem; }
              #summary-table th, #summary-table td { white-space: normal; }
            }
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
                <h1>🗓️ Live Timeline</h1>
                <div class="page-subtitle">Live sessions by host and channel (WIB). <span class="info-i" data-tip="History is grouped by start day. Sessions crossing midnight remain visible.">!</span></div>
            </div>
        </div>
        NAV_HTML_PLACEHOLDER

        <div class="card">
            <h2>Live Sessions <span id="period-label" class="period-badge clickable" role="button" tabindex="0" title="Click for period details"></span></h2>
            <div class="tl-controls">
                <div class="group">
                    <label for="tl-mode">Mode</label>
                    <select id="tl-mode">
                        <option value="day">Daily</option>
                        <option value="week">Weekly</option>
                        <option value="month">Monthly</option>
                        <option value="custom">Custom</option>
                    </select>
                </div>
                <div class="group grow" id="anchor-group">
                    <button class="tl-btn btn-secondary icon" id="tl-prev" title="Previous">◀</button>
                    <input type="date" id="tl-date" value="{{ date_str }}">
                    <button class="tl-btn btn-secondary icon" id="tl-next" title="Next">▶</button>
                    <button class="tl-btn" id="tl-today">Today</button>
                </div>
                <div class="group grow" id="custom-group" style="display:none;">
                    <label for="tl-start">From</label>
                    <input type="date" id="tl-start" value="{{ start_str }}">
                    <label for="tl-end">To</label>
                    <input type="date" id="tl-end" value="{{ end_str }}">
                    <button class="tl-btn" id="tl-apply">Apply</button>
                </div>
                <div class="group half">
                    <label>Zoom</label>
                    <button class="tl-btn btn-secondary icon" id="tl-zoom-out" title="Zoom out">−</button>
                    <button class="tl-btn btn-secondary icon" id="tl-zoom-in" title="Zoom in">+</button>
                </div>
                <div class="group half">
                    <label>Rows</label>
                    <button class="tl-btn btn-secondary icon" id="tl-row-down" title="Compact">−</button>
                    <button class="tl-btn btn-secondary icon" id="tl-row-up" title="Expand">+</button>
                </div>
                <div class="group">
                    <label class="inline-check" style="margin:0; font-size:0.78rem; font-weight:600; color:#e2e8f0; text-transform:none; letter-spacing:0;"><input type="checkbox" id="tl-hide-details"> Hide details <span class="info-i" data-tip="Hide bar time labels and duration breakdowns.">!</span></label>
                    <label class="inline-check" style="margin:0; font-size:0.78rem; font-weight:600; color:#e2e8f0; text-transform:none; letter-spacing:0;"><input type="checkbox" id="tl-merge-hosts"> Merge hosts <span class="info-i" data-tip="Combine the same host across channels into one row (hours summed).">!</span></label>
                </div>
                <div class="group">
                    <button class="tl-btn btn-secondary" id="tl-reset">Reset</button>
                    <button class="tl-btn" id="tl-reload">Reload</button>
                </div>
            </div>
            <details class="tl-legend-box">
                <summary>ℹ️ Display info</summary>
                <div class="tl-legend">X: time (WIB). Y: host (grouped by channel, or merged by host). Each host has its own color. Nearby sessions are merged. Red line = now.</div>
            </details>
            <div id="tl-status" class="section-note">Loading...</div>
            <div class="tl-wrap" id="tl-wrap">
                <div class="tl-inner" id="tl-inner"></div>
            </div>
        </div>

        <div class="card" id="summary-card">
            <h2 id="summary-title">Summary</h2>
            <div class="table-scroll">
                <table id="summary-table">
                    <thead>
                        <tr>
                            <th>Host</th>
                            <th>Stream account (channel)</th>
                            <th id="sum-dur-head">Total duration</th>
                            <th id="sum-coin-head">Total coins</th>
                        </tr>
                    </thead>
                    <tbody id="summary-body">
                        <tr><td colspan="4" class="empty-state">Loading...</td></tr>
                    </tbody>
                </table>
            </div>
        </div>

        <div class="tl-detail" id="tl-detail" role="dialog" aria-label="Session details">
            <button class="close" id="tl-detail-close" title="Close">×</button>
            <h3>Session details</h3>
            <div id="tl-detail-body"></div>
        </div>

        AUTO_REFRESH_JS_PLACEHOLDER
        <script>
        (function(){
            const modeSel = document.getElementById('tl-mode');
            const dateInput = document.getElementById('tl-date');
            const startInput = document.getElementById('tl-start');
            const endInput = document.getElementById('tl-end');
            const customGroup = document.getElementById('custom-group');
            const anchorGroup = document.getElementById('anchor-group');
            const inner = document.getElementById('tl-inner');
            const wrap = document.getElementById('tl-wrap');
            const statusEl = document.getElementById('tl-status');
            const detail = document.getElementById('tl-detail');
            const detailBody = document.getElementById('tl-detail-body');
            const detailTitle = detail.querySelector('h3');
            const periodLabel = document.getElementById('period-label');
            const summaryTitle = document.getElementById('summary-title');
            const sumDurHead = document.getElementById('sum-dur-head');
            const sumCoinHead = document.getElementById('sum-coin-head');
            let pxPerHour = 90;
            let autoFit = true;
            let resetScroll = true;
            let rowHeight = 30;
            let currentData = null;
            let drag = null;
            let nowBaseMin = null;
            let nowBaseMs = 0;
            let rangeStartMs = NaN;
            let hideDetails = false;
            let mergeHosts = false;

            function nowWibParts(){
                try {
                    const parts = new Intl.DateTimeFormat('en-GB', { timeZone:'Asia/Jakarta', year:'numeric', month:'2-digit', day:'2-digit', hour:'2-digit', minute:'2-digit', second:'2-digit', hour12:false }).formatToParts(new Date());
                    const get = t => (parts.find(p=>p.type===t)||{}).value || '';
                    let h = parseInt(get('hour'), 10); if (isNaN(h)) h = 0; if (h === 24) h = 0;
                    return { y:+get('year'), mo:+get('month'), d:+get('day'), h:h, mi:+(get('minute')||0), s:+(get('second')||0) };
                } catch(e) { return null; }
            }
            function nowWibLabel(){
                const p = nowWibParts(); if (!p) return '';
                return pad(p.y)+'-'+pad(p.mo)+'-'+pad(p.d)+' '+pad(p.h)+':'+pad(p.mi)+' WIB';
            }

            function currentNowMin(){
                // Prefer device clock relative to range_start (accurate even if server clock is off).
                if (!isNaN(rangeStartMs)) {
                    return (Date.now() - rangeStartMs) / 60000.0;
                }
                // Fallback: derive from current WIB clock if range_start unavailable.
                const p = nowWibParts();
                if (p && currentData && currentData.range_start) {
                    const rs = Date.parse(currentData.range_start);
                    if (!isNaN(rs)) {
                        rangeStartMs = rs;
                        return (Date.now() - rangeStartMs) / 60000.0;
                    }
                }
                if (nowBaseMin === null) return NaN;
                return nowBaseMin + (Date.now() - nowBaseMs) / 60000.0;
            }

            function pad(n){ return String(n).padStart(2,'0'); }
            function esc(s){ return String(s==null?'':s).replace(/[&<>"']/g, c=>({ '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;' }[c])); }
            function toDateStr(d){ return d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate()); }
            function parseDate(str){ const d=new Date((str||'')+'T00:00:00'); return isNaN(d)?null:d; }
            function shiftDateStr(str, delta){ const d=parseDate(str); if(!d) return str; d.setDate(d.getDate()+delta); return toDateStr(d); }
            function shiftMonthStr(str, delta){ const d=parseDate(str); if(!d) return str; const day=d.getDate(); d.setMonth(d.getMonth()+delta,1); const last=new Date(d.getFullYear(), d.getMonth()+1, 0).getDate(); d.setDate(Math.min(day,last)); return toDateStr(d); }

            function fmtDur(sec){
                sec = Math.max(0, Math.round(Number(sec)||0));
                const h = Math.floor(sec/3600), m = Math.floor((sec%3600)/60), s = sec%60;
                const parts = [];
                if (h) parts.push(h+'h');
                parts.push(m+'m');
                if (!h) parts.push(s+'s');
                return parts.join(' ');
            }
            function fmtDurParts(durations){
                const arr = (durations && durations.length) ? durations : [0];
                const total = arr.reduce((a,b)=>a+(Number(b)||0),0);
                let text = fmtDur(total);
                if (!hideDetails && arr.length > 1) {
                    text += ' <small style="color:#94a3b8">(' + arr.map(d=>fmtDur(d)).join(' + ') + ')</small>';
                }
                return text;
            }
            function fmtTick(mins, mode){
                const m = Math.round(Number(mins)||0);
                const day = Math.floor(m/1440);
                const mm = ((m%1440)+1440)%1440;
                const hh = Math.floor(mm/60), mi = mm%60;
                if (mode === 'day') {
                    if (day > 0) return '+'+day+'d '+pad(hh)+':'+pad(mi);
                    return pad(hh)+':'+pad(mi);
                } else {
                    const rs = currentData && currentData.range_start ? new Date(currentData.range_start) : null;
                    if (rs && !isNaN(rs)) {
                        const d = new Date(rs.getTime() + m*60000);
                        return pad(d.getDate())+'/'+pad(d.getMonth()+1)+' '+pad(d.getHours())+':00';
                    }
                    return pad(hh)+':00';
                }
            }
            function fmtRangeLabel(data){
                if (!data) return '';
                const s = data.start, e = data.end;
                if (data.mode === 'day') return s;
                if (s === e) return s;
                return s + ' to ' + e;
            }
            function modeTitle(mode){
                if (mode === 'week') return 'Weekly';
                if (mode === 'month') return 'Monthly';
                if (mode === 'custom') return 'Period';
                return 'Daily';
            }

            function syncUrl(){
                const params = new URLSearchParams();
                params.set('mode', modeSel.value);
                params.set('date', dateInput.value);
                if (modeSel.value === 'custom') { params.set('start', startInput.value); params.set('end', endInput.value); }
                const url = new URL(window.location.href);
                url.search = params.toString();
                window.history.replaceState({}, '', url.toString());
            }

            function updateModeUI(){
                const m = modeSel.value;
                customGroup.style.display = (m === 'custom') ? 'inline-flex' : 'none';
                anchorGroup.style.display = (m === 'custom') ? 'none' : 'inline-flex';
            }

            function setMode(mode, reload){
                modeSel.value = mode;
                updateModeUI();
                syncUrl();
                if (reload !== false) load();
            }

            function navigate(delta){
                const m = modeSel.value;
                if (m === 'custom') return;
                let d = dateInput.value;
                if (m === 'day') d = shiftDateStr(d, delta);
                else if (m === 'week') d = shiftDateStr(d, delta*7);
                else if (m === 'month') d = shiftMonthStr(d, delta);
                dateInput.value = d;
                syncUrl();
                load();
            }

            function hostColor(key, merged){
                key = String(key || '');
                let h = 0;
                for (let i = 0; i < key.length; i++) h = ((h * 31) + key.charCodeAt(i)) >>> 0;
                const hue = h % 360;
                const sat = 62;
                const light = merged ? 48 : 40;
                const bg = 'hsl(' + hue + ',' + sat + '%,' + light + '%)';
                const border = 'hsla(' + hue + ',' + Math.min(85, sat + 18) + '%,' + Math.min(78, light + 28) + '%,' + (merged ? 0.55 : 0.45) + ')';
                return { bg: bg, border: border };
            }

            function buildModel(data){
                const sessions = Array.isArray(data.sessions)?data.sessions:[];
                if (mergeHosts) {
                    const hostMap = new Map();
                    sessions.forEach(s => {
                        const host = (s.host_name && s.host_name !== '-') ? s.host_name : null;
                        if (!host) return;
                        const hKey = (s.host_key || host.toLowerCase());
                        if (!hostMap.has(hKey)) hostMap.set(hKey, { key: hKey, name: host, sessions: [], channels: new Set(), accounts: new Set() });
                        const hr = hostMap.get(hKey);
                        hr.sessions.push(s);
                        if (s.channel_name) hr.channels.add(s.channel_name);
                        if (s.tiktok_username) hr.accounts.add(s.tiktok_username);
                    });
                    const rows = Array.from(hostMap.values()).sort((a,b)=> (a.name||'').localeCompare(b.name||''));
                    rows.forEach(r => { r.channelCount = r.channels.size; r.accountCount = r.accounts.size; });
                    return { mergedHosts: true, rows: rows };
                }
                const chanMap = new Map();
                sessions.forEach(s => {
                    const host = (s.host_name && s.host_name !== '-') ? s.host_name : null;
                    if (!host) return;
                    const chKey = (s.tiktok_username||'').toLowerCase() || ('ch:'+s.channel_name);
                    if (!chanMap.has(chKey)) chanMap.set(chKey, { key: chKey, name: s.channel_name || s.tiktok_username || '-', account: s.tiktok_username || '', hosts: new Map() });
                    const ch = chanMap.get(chKey);
                    const hKey = (s.host_key || host.toLowerCase());
                    if (!ch.hosts.has(hKey)) ch.hosts.set(hKey, { key: hKey, name: host, sessions: [] });
                    ch.hosts.get(hKey).sessions.push(s);
                });
                const channels = Array.from(chanMap.values()).sort((a,b)=> (a.name||'').localeCompare(b.name||''));
                channels.forEach(ch => { ch.hostRows = Array.from(ch.hosts.values()).sort((a,b)=> (a.name||'').localeCompare(b.name||'')); });
                return { mergedHosts: false, channels: channels };
            }

            function chooseTickStep(pxPerHour, totalHours, mode){
                const targetPx = mode === 'day' ? 70 : 90;
                const stepsHour = mode === 'day' ? [1,2,3,4,6,8,12] : [6,12,24,48,72,168];
                for (let i=0;i<stepsHour.length;i++){ if (stepsHour[i]*pxPerHour >= targetPx) return stepsHour[i]; }
                return stepsHour[stepsHour.length-1];
            }

            function fitPxPerHour(totalHours){
                // Fit the whole period into the visible chart width so all bars
                // are visible by default. The user can still zoom in manually.
                const labelW = window.matchMedia('(max-width: 760px)').matches ? 118 : 200;
                const avail = Math.max(160, (wrap.clientWidth || 0) - labelW - 4);
                const raw = avail / Math.max(1, totalHours);
                return Math.max(1.5, Math.min(120, raw));
            }

            function render(){
                if (!currentData) return;
                const data = currentData;
                const model = buildModel(data);
                const isMergedView = !!model.mergedHosts;
                const totalMin = Math.max(1, Number(data.range_total_min)||1440);
                const totalHours = totalMin / 60.0;
                if (autoFit) pxPerHour = fitPxPerHour(totalHours);
                const timelineWidth = Math.max(200, totalHours * pxPerHour);
                const labelW = 200;
                const mode = data.mode || 'day';

                periodLabel.textContent = '(' + fmtRangeLabel(data) + ')';
                const mt = modeTitle(mode);
                summaryTitle.textContent = 'Summary (' + mt + ')' + (isMergedView ? ' · hosts merged' : '');
                sumDurHead.textContent = 'Total duration (' + mt.toLowerCase() + ')';
                sumCoinHead.textContent = 'Total coins (' + mt.toLowerCase() + ')';

                const empty = isMergedView ? (!(model.rows && model.rows.length)) : (!(model.channels && model.channels.length));
                const cornerLabel = isMergedView ? 'Host' : 'Channel / Host';
                if (empty) {
                    const step = chooseTickStep(pxPerHour, totalHours, mode);
                    let hours = '';
                    for (let h=0; h<=Math.ceil(totalHours); h+=step) {
                        const left = Math.min(timelineWidth, h*pxPerHour);
                        hours += '<div class="tl-hour-mark" style="left:'+left+'px">'+esc(fmtTick(h*60, mode))+'</div>';
                    }
                    inner.innerHTML = '<div class="tl-header"><div class="tl-corner">'+cornerLabel+'</div><div class="tl-hours" style="width:'+timelineWidth+'px">'+hours+'</div></div><div class="tl-empty">No live sessions with a detected host in this period.</div>';
                    renderSummary(data.summary||[], mode);
                    const wibNowE = nowWibLabel();
                    statusEl.textContent = 'Period ' + fmtRangeLabel(data) + ' · no data.' + (wibNowE ? (' Now: ' + wibNowE + '.') : '');
                    return;
                }

                const step = chooseTickStep(pxPerHour, totalHours, mode);
                let hours = '';
                for (let h=0; h<=Math.ceil(totalHours)+0.001; h+=step) {
                    if (h*60 > totalMin + 0.01) break;
                    const left = Math.min(timelineWidth, h*pxPerHour);
                    hours += '<div class="tl-hour-mark" style="left:'+left+'px">'+esc(fmtTick(h*60, mode))+'</div>';
                }

                function renderBar(s, hostKey){
                    const left = (Number(s.seg_start_min)||0)/60*pxPerHour;
                    const right = (Number(s.seg_end_min)||0)/60*pxPerHour;
                    const w = Math.max(2, right-left);
                    const merged = (Number(s.merged_count)||1) > 1;
                    const label = shortLabel(s, mode);
                    const c = hostColor(hostKey || s.host_key || s.host_name, merged);
                    const txt = hideDetails ? '' : '<div class="txt">'+esc(label)+'</div>';
                    return '<div class="tl-bar '+(merged?'merged':'')+'" data-sid="'+esc(String((s.session_ids||[s.session_id]).join(',')))+'" '
                         + 'style="left:'+left+'px;width:'+w+'px;background:'+c.bg+';border-color:'+c.border+'" '
                         + 'title="'+esc(label+' · '+(s.channel_name||'')+' · '+(s.host_name||''))+'">'+txt+'</div>';
                }

                let body = '';
                let rowIndex = 0;
                if (isMergedView) {
                    (model.rows || []).forEach(hr => {
                        let bars = gridLines(totalMin, rowHeight, mode);
                        (hr.sessions || []).forEach((s) => { bars += renderBar(s, hr.key); });
                        const sub = (hr.channelCount || 0) > 1 ? (hr.channelCount + ' channels') : ((hr.channelCount || 0) === 1 ? '1 channel' : 'Host');
                        body += '<div class="tl-row" style="height:'+rowHeight+'px">'
                             +  '<div class="tl-label"><div>'+esc(hr.name)+'</div><div class="sub">'+esc(sub)+'</div></div>'
                             +  '<div class="tl-track" style="width:'+timelineWidth+'px;height:'+rowHeight+'px">'+bars+'</div></div>';
                        rowIndex++;
                    });
                } else {
                    (model.channels || []).forEach(ch => {
                        body += '<div class="tl-row group-row" style="height:'+rowHeight+'px">'
                             +  '<div class="tl-label"><div>'+esc(ch.name)+'</div><div class="sub">@'+esc(ch.account)+'</div></div>'
                             +  '<div class="tl-track" style="width:'+timelineWidth+'px;height:'+rowHeight+'px">'
                             +    gridLines(totalMin, rowHeight, mode)
                             +  '</div></div>';
                        rowIndex++;
                        (ch.hostRows || []).forEach(hr => {
                            let bars = gridLines(totalMin, rowHeight, mode);
                            (hr.sessions || []).forEach((s) => { bars += renderBar(s, hr.key); });
                            body += '<div class="tl-row" style="height:'+rowHeight+'px">'
                                 +  '<div class="tl-label"><div>'+esc(hr.name)+'</div><div class="sub">Host</div></div>'
                                 +  '<div class="tl-track" style="width:'+timelineWidth+'px;height:'+rowHeight+'px">'+bars+'</div></div>';
                            rowIndex++;
                        });
                    });
                }

                // now line (real-time position within range)
                let nowLine = '';
                const nowMin = currentNowMin();
                const hasNow = (!isNaN(nowMin) && nowMin >= 0 && nowMin <= totalMin);
                if (hasNow) {
                    nowLine = '<div class="tl-now" style="height:'+ (rowIndex*rowHeight) +'px"></div>';
                }

                inner.innerHTML = ''
                  + '<div class="tl-header"><div class="tl-corner">'+cornerLabel+'</div><div class="tl-hours" style="width:'+timelineWidth+'px">'+hours+'</div></div>'
                  + '<div class="tl-body" style="height:'+ (rowIndex*rowHeight) +'px">'+body+nowLine+'</div>';

                // Position the now line relative to the track area (after the sticky label
                // column). The label column width changes on mobile, so measure it.
                if (hasNow) {
                    const nowEl = inner.querySelector('.tl-now');
                    const labEl = inner.querySelector('.tl-label');
                    const labW = labEl ? labEl.getBoundingClientRect().width : labelW;
                    if (nowEl) {
                        nowEl.style.left = (labW + nowMin/60*pxPerHour) + 'px';
                    }
                }

                if (resetScroll) {
                    wrap.scrollLeft = 0;
                    wrap.scrollTop = 0;
                    resetScroll = false;
                }

                inner.querySelectorAll('.tl-bar').forEach(el => {
                    el.addEventListener('click', (e) => {
                        e.stopPropagation();
                        const sid = (el.getAttribute('data-sid')||'').split(',')[0];
                        const s = (data.sessions||[]).find(x => String((x.session_ids||[x.session_id])[0]) === String(sid));
                        if (s) showDetail(s);
                    });
                });

                renderSummary(data.summary||[], mode);
                const totalSessions = (data.sessions||[]).length;
                const totalParts = (data.sessions||[]).reduce((a,s)=>a+(Number(s.merged_count)||1),0);
                const wibNow = nowWibLabel();
                if (isMergedView) {
                    const hostCount = (model.rows || []).length;
                    statusEl.textContent = 'Period ' + fmtRangeLabel(data) + ' · ' + hostCount + ' hosts, ' + totalSessions + ' bars' + (totalParts!==totalSessions ? (' ('+totalParts+' sessions merged)') : '') + '. Hosts merged across channels.' + (wibNow ? (' Now: ' + wibNow + '.') : '');
                } else {
                    const chanCount = (model.channels || []).length;
                    statusEl.textContent = 'Period ' + fmtRangeLabel(data) + ' · ' + chanCount + ' channels, ' + totalSessions + ' bars' + (totalParts!==totalSessions ? (' ('+totalParts+' sessions merged)') : '') + '.' + (wibNow ? (' Now: ' + wibNow + '.') : '');
                }
            }

            function shortLabel(s, mode){
                const st = (s.start_time||'').slice(11,16) || '';
                const et = s.is_open ? 'now' : ((s.end_time||'').slice(11,16) || '');
                if (mode === 'day') return st+'–'+et;
                const sd = (s.start_time||'').slice(5,10).replace('-','/');
                const ed = s.is_open ? '' : ((s.end_time||'').slice(5,10).replace('-','/'));
                if (!s.is_open && ed && ed !== sd) return sd+' '+st+'–'+ed+' '+et;
                return sd+' '+st+'–'+et;
            }

            function gridLines(totalMin, height, mode){
                const totalHours = totalMin/60.0;
                const step = chooseTickStep(pxPerHour, totalHours, mode);
                let g = '';
                for (let h=0; h<=Math.ceil(totalHours)+0.001; h+=step) {
                    if (h*60 > totalMin + 0.01) break;
                    const left = h*pxPerHour;
                    let cls = 'tl-gridline';
                    if (mode === 'day') {
                        if (h % 24 === 0) cls += ' day';
                        else if (h % 6 === 0) cls += ' major';
                    } else {
                        if (h % 24 === 0) cls += ' day';
                        else if (h % 12 === 0) cls += ' major';
                    }
                    g += '<div class="'+cls+'" style="left:'+left+'px;height:'+height+'px"></div>';
                }
                return g;
            }

            function showDetail(s){
                if (detailTitle) detailTitle.textContent = 'Session details';
                const merged = (Number(s.merged_count)||1) > 1;
                const rows = [
                    ['Target channel', (s.channel_name||'-') + (s.tiktok_username? ' (@'+s.tiktok_username+')':'')],
                    ['Detected host', s.host_name || '-'],
                    ['Start', s.start_time || '-'],
                    ['End', s.end_time || (s.is_open ? 'Live (not closed)' : '-')],
                    ['Total duration', fmtDur(s.duration_seconds||0)],
                    ['Total coins', (Number(s.total_coins)||0).toLocaleString('id-ID') + ' c'],
                    ['Status', s.is_open ? 'Live' : 'Ended'],
                ];
                if (merged) {
                    rows.splice(4, 0, ['Merged', s.merged_count + ' nearby sessions merged. ID: ' + esc((s.session_ids||[]).join(', '))]);
                    rows.push(['Part durations', (s.part_durations||[]).map(d=>fmtDur(d)).join(' + ') || '-']);
                } else {
                    rows.splice(4, 0, ['Session ID', (s.session_ids||[s.session_id]).join(', ')]);
                }
                let html = '<table><tbody>';
                rows.forEach(r => { html += '<tr><th style="width:42%">'+esc(String(r[0]))+'</th><td>'+String(r[1]).replace(/</g,'&lt;').replace(/>/g,'&gt;')+'</td></tr>'; });
                html += '</tbody></table>';
                detailBody.innerHTML = html;
                detail.style.display = 'block';
            }

            function showPeriodDetail(){
                if (!currentData) return;
                if (detailTitle) detailTitle.textContent = 'Period details';
                const sessions = (currentData.sessions || []).slice().sort((a,b)=>{
                    return String(a.start_time||'').localeCompare(String(b.start_time||''));
                });
                if (!sessions.length) {
                    detailBody.innerHTML = '<div class="empty-state">No sessions in this period.</div>';
                    detail.style.display = 'block';
                    return;
                }
                let totalDuration = 0, totalCoins = 0;
                const rows = sessions.map((s, idx) => {
                    totalDuration += Number(s.duration_seconds) || 0;
                    totalCoins += Number(s.total_coins) || 0;
                    const start = (s.start_time || '').slice(0,16);
                    const end = s.is_open ? 'live' : ((s.end_time || '').slice(11,16) || '-');
                    const channel = (s.channel_name || '-') + (s.tiktok_username ? ' (@'+s.tiktok_username+')' : '');
                    return '<tr data-idx="'+idx+'">'
                        + '<td>'+esc(start)+'<br><small style="color:#94a3b8">to '+esc(end)+'</small></td>'
                        + '<td><strong>'+esc(s.host_name || '-')+'</strong></td>'
                        + '<td>'+esc(channel)+'</td>'
                        + '<td>'+esc(fmtDur(s.duration_seconds||0))+'</td>'
                        + '<td>'+((Number(s.total_coins)||0).toLocaleString('id-ID'))+' c</td>'
                        + '</tr>';
                }).join('');
                detailBody.innerHTML = '<div class="muted" style="margin-bottom:8px;">Period <strong>'
                    + esc(fmtRangeLabel(currentData)) + '</strong> · ' + sessions.length + ' sessions · total '
                    + esc(fmtDur(totalDuration)) + ' · ' + totalCoins.toLocaleString('id-ID') + ' c</div>'
                    + '<table><thead><tr><th>Start</th><th>Host</th><th>Channel</th><th>Duration</th><th>Coins</th></tr></thead><tbody>'
                    + rows + '</tbody></table>'
                    + '<div class="field-help" style="margin-top:6px;">Click a row for session details.</div>';
                detailBody.querySelectorAll('tr[data-idx]').forEach(tr => {
                    tr.style.cursor = 'pointer';
                    tr.addEventListener('click', () => {
                        const s = sessions[Number(tr.getAttribute('data-idx'))];
                        if (s) showDetail(s);
                    });
                });
                detail.style.display = 'block';
            }

            function displaySummary(summary){
                if (!mergeHosts) return Array.isArray(summary) ? summary : [];
                const byHost = new Map();
                (summary || []).forEach(r => {
                    const hostName = r.host_name && r.host_name !== '-' ? r.host_name : '-';
                    const key = (r.host_key || (hostName !== '-' ? hostName.toLowerCase() : ('__' + (r.account || ''))));
                    if (!byHost.has(key)) {
                        byHost.set(key, {
                            host_name: hostName,
                            host_key: r.host_key || '',
                            accounts: new Set(),
                            channels: new Set(),
                            total_duration: 0,
                            session_durations: [],
                            session_count: 0,
                            total_coins: 0,
                        });
                    }
                    const e = byHost.get(key);
                    if (e.host_name === '-' && hostName !== '-') e.host_name = hostName;
                    if (r.account) e.accounts.add(r.account);
                    if (r.channel_name) e.channels.add(r.channel_name);
                    e.total_duration += Number(r.total_duration) || 0;
                    const parts = (r.session_durations && r.session_durations.length) ? r.session_durations : (r.total_duration ? [r.total_duration] : []);
                    parts.forEach(p => e.session_durations.push(Number(p) || 0));
                    e.session_count += Number(r.session_count) || 0;
                    e.total_coins += Number(r.total_coins) || 0;
                });
                return Array.from(byHost.values()).map(e => {
                    const accArr = Array.from(e.accounts);
                    const chArr = Array.from(e.channels);
                    let channel_name = '—', account = '';
                    if (accArr.length === 1) { account = accArr[0]; channel_name = chArr[0] || accArr[0]; }
                    else if (accArr.length > 1) { channel_name = accArr.length + ' accounts'; account = ''; }
                    return {
                        host_name: e.host_name,
                        host_key: e.host_key,
                        account: account,
                        channel_name: channel_name,
                        total_duration: e.total_duration,
                        session_durations: e.session_durations,
                        session_count: e.session_count,
                        total_coins: e.total_coins,
                        merged_host: true,
                    };
                }).sort((a,b)=> ((a.host_name||'').toLowerCase().localeCompare((b.host_name||'').toLowerCase())));
            }

            function renderSummary(summary, mode){
                const tbody = document.getElementById('summary-body');
                const rows = displaySummary(summary);
                if (!rows.length) {
                    tbody.innerHTML = '<tr><td colspan="4" class="empty-state">No data for this period.</td></tr>';
                    return;
                }
                tbody.innerHTML = rows.map(r => {
                    const host = r.host_name && r.host_name !== '-' ? r.host_name : '-';
                    let accountHtml = '';
                    if (r.merged_host && !r.account) {
                        accountHtml = esc(r.channel_name || '—') + ' <span class="info-i" data-tip="Combined across channels/accounts.">!</span>';
                    } else {
                        accountHtml = esc(r.channel_name || r.account || '-') + (r.account ? ' <small style="color:#94a3b8">@'+esc(r.account)+'</small>' : '');
                    }
                    const dur = fmtDurParts(r.session_durations && r.session_durations.length ? r.session_durations : [r.total_duration||0]);
                    const coins = (Number(r.total_coins)||0).toLocaleString('id-ID') + ' c';
                    return '<tr>'
                        + '<td>' + (host === '-' ? '<span style="color:#94a3b8">-</span>' : '<strong>'+esc(host)+'</strong>') + '</td>'
                        + '<td>' + accountHtml + '</td>'
                        + '<td>' + dur + '</td>'
                        + '<td><span class="badge" style="background:#ca8a04;">' + coins + '</span></td>'
                        + '</tr>';
                }).join('');
            }

            async function load(){
                const mode = modeSel.value;
                const params = new URLSearchParams();
                params.set('mode', mode);
                params.set('date', dateInput.value);
                if (mode === 'custom') { params.set('start', startInput.value); params.set('end', endInput.value); }
                syncUrl();
                statusEl.textContent = 'Loading...';
                try {
                    const res = await fetch('/admin/timeline/data?' + params.toString(), { cache: 'no-store' });
                    const data = await res.json();
                    if (!res.ok) throw new Error(data && data.error || ('HTTP '+res.status));
                    currentData = data;
                    if (data.date) dateInput.value = data.date;
                    if (data.start) startInput.value = data.start;
                    if (data.end) endInput.value = data.end;
                    nowBaseMin = Number(data.now_min);
                    if (isNaN(nowBaseMin)) nowBaseMin = null;
                    nowBaseMs = Date.now();
                    rangeStartMs = Date.parse(data.range_start || '');
                    if (isNaN(rangeStartMs)) rangeStartMs = NaN;
                    resetScroll = true;
                    render();
                } catch(e){
                    statusEl.textContent = 'Failed to load data: ' + (e && e.message ? e.message : e);
                    inner.innerHTML = '<div class="tl-empty">Failed to load timeline.</div>';
                    document.getElementById('summary-body').innerHTML = '<tr><td colspan="4" class="empty-state">Failed to load data.</td></tr>';
                }
            }

            // controls
            modeSel.onchange = ()=> { autoFit = true; resetScroll = true; updateModeUI(); syncUrl(); load(); };
            dateInput.onchange = ()=> { syncUrl(); load(); };
            document.getElementById('tl-prev').onclick = ()=> navigate(-1);
            document.getElementById('tl-next').onclick = ()=> navigate(1);
            document.getElementById('tl-today').onclick = ()=> { dateInput.value = '{{ _today }}'; startInput.value = '{{ _today }}'; endInput.value = '{{ _today }}'; syncUrl(); load(); };
            document.getElementById('tl-apply').onclick = ()=> { if (endInput.value < startInput.value) endInput.value = startInput.value; syncUrl(); load(); };
            startInput.onchange = ()=> { if (endInput.value < startInput.value) endInput.value = startInput.value; };
            document.getElementById('tl-zoom-in').onclick = ()=> { autoFit = false; pxPerHour = Math.min(600, pxPerHour + 15); render(); };
            document.getElementById('tl-zoom-out').onclick = ()=> { autoFit = false; pxPerHour = Math.max(2, pxPerHour - 15); render(); };
            document.getElementById('tl-row-up').onclick = ()=> { rowHeight = Math.min(80, rowHeight + 4); render(); };
            document.getElementById('tl-row-down').onclick = ()=> { rowHeight = Math.max(18, rowHeight - 4); render(); };
            const hideDetailsEl = document.getElementById('tl-hide-details');
            const mergeHostsEl = document.getElementById('tl-merge-hosts');
            if (hideDetailsEl) hideDetailsEl.onchange = function(){ hideDetails = !!hideDetailsEl.checked; render(); };
            if (mergeHostsEl) mergeHostsEl.onchange = function(){ mergeHosts = !!mergeHostsEl.checked; render(); };
            document.getElementById('tl-reset').onclick = ()=> { autoFit = true; resetScroll = true; pxPerHour = 90; rowHeight = 30; if (hideDetailsEl) { hideDetailsEl.checked = false; hideDetails = false; } if (mergeHostsEl) { mergeHostsEl.checked = false; mergeHosts = false; } render(); };
            document.getElementById('tl-reload').onclick = ()=> load();
            document.getElementById('tl-detail-close').onclick = ()=> { detail.style.display = 'none'; };
            document.addEventListener('click', (e)=>{ if (detail.style.display==='block' && !detail.contains(e.target) && !(e.target.closest && (e.target.closest('.tl-bar') || e.target.closest('#period-label')))) detail.style.display='none'; });

            // Clicking the period label opens a full detail list for the period.
            periodLabel.onclick = (e)=>{ e.stopPropagation(); showPeriodDetail(); };
            periodLabel.onkeydown = (e)=>{
                if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); showPeriodDetail(); }
            };

            // Keep the fit-to-width view in sync when the window grows/shrinks.
            let resizeTimer = null;
            window.addEventListener('resize', ()=>{
                if (!autoFit || !currentData) return;
                if (resizeTimer) clearTimeout(resizeTimer);
                resizeTimer = setTimeout(()=>{ render(); }, 150);
            });

            // drag to pan
            wrap.addEventListener('mousedown', (e)=>{
                if (e.target.closest('.tl-bar')) return;
                drag = { x: e.clientX, y: e.clientY, sl: wrap.scrollLeft, st: wrap.scrollTop };
                wrap.style.cursor = 'grabbing';
            });
            window.addEventListener('mousemove', (e)=>{
                if (!drag) return;
                wrap.scrollLeft = drag.sl - (e.clientX - drag.x);
                wrap.scrollTop = drag.st - (e.clientY - drag.y);
            });
            window.addEventListener('mouseup', ()=>{ if (drag){ drag=null; wrap.style.cursor=''; } });

            // Ctrl+wheel zoom time
            wrap.addEventListener('wheel', (e)=>{
                if (!e.ctrlKey) return;
                e.preventDefault();
                autoFit = false;
                pxPerHour = Math.max(2, Math.min(600, pxPerHour + (e.deltaY < 0 ? 10 : -10)));
                render();
            }, { passive: false });

            // init from server (|tojson avoids script-context breakout)
            modeSel.value = {{ mode_json|tojson }};
            dateInput.value = {{ date_json|tojson }};
            startInput.value = {{ start_json|tojson }};
            endInput.value = {{ end_json|tojson }};
            updateModeUI();
            load();
            // Keep "now" line accurate without refetching; recompute from server baseline.
            setInterval(()=>{ if (currentData && nowBaseMin !== null) render(); }, 30000);
        })();
        </script>
    </body>
    </html>
    """.replace("BASE_CSS_PLACEHOLDER", BASE_CSS).replace("NAV_HTML_PLACEHOLDER", NAV_HTML).replace("AUTO_REFRESH_JS_PLACEHOLDER", AUTO_REFRESH_JS)

    return render_template_string(
        html,
        date_str=date_str,
        start_str=start,
        end_str=end,
        _today=today,
        mode_json=mode,
        date_json=date_str,
        start_json=start,
        end_json=end,
    )

