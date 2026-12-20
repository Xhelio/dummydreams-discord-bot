# Deployment Guide — Test vs Stable

This project supports two fully separate deployments:

| | **Stable** | **Test** |
|---|---|---|
| Git branch | `main` | `staging` |
| Discord bot | Official bot application | Separate test bot application |
| Token | `DISCORD_TOKEN` (stable) | `DISCORD_TOKEN` (test) |
| Database | Production Turso DB | Separate test Turso DB |
| Hosting | `dummydreams-discord-bot` | `dummydreams-test` |
| `BOT_ENV` | `stable` | `test` |
| `EXPECTED_GUILD_ID` | Official server ID | Test server ID |
| `DEBUG_MODE` | `0` | `1` (optional) |

Never share a token, database, or hosting process between the two.

---

## 1. Configuration matrix

Every variable the code reads. Fill each column with the value for that
deployment.

| Variable | Stable | Test | Required | Notes |
|---|---|---|---|---|
| `DISCORD_TOKEN` | stable bot token | test bot token | yes | Different Discord applications |
| `TURSO_DATABASE_URL` | `libsql://dummydreams-stable-...` | `libsql://dummydreams-test-...` | yes (prod) | Different databases |
| `TURSO_AUTH_TOKEN` | stable DB token | test DB token | yes (prod) | Rotate if leaked |
| `BOT_ENV` | `stable` | `test` | recommended | `test` labels the presence with `TEST` |
| `APP_ENV` | — | — | no | Alias for `BOT_ENV`; `BOT_ENV` wins |
| `EXPECTED_GUILD_ID` | official guild ID | test guild ID | recommended | Logs a warning if the bot joins the wrong guild |
| `ADMIN_USERNAME` | strong username | strong username | recommended | Enables HTTP Basic Auth on `/admin` |
| `ADMIN_PASSWORD` | strong password | strong password | recommended | Must be set together with the username |
| `ANNOUNCEMENT_CHANNEL_ID` | official channel | test channel | optional | Fallback only; admin panel setting wins |
| `VERIFIED_ROLE_ID` | official role | test role | optional | Fallback only; admin panel setting wins |
| `API_SECRET_KEY` | random string | random string | optional | Protects `POST /api/announcement` |
| `API_BOT_KEYS` | comma-separated keys | comma-separated keys | optional | Per-bot API keys for external bots, accepted alongside `API_SECRET_KEY` |
| `SIGN_API_KEY` / `TIKTOK_SIGN_API_KEY` | provider key | provider key | optional | TikTokLive signing key |
| `PORT` | set by host | set by host | no | Render/Replit inject it |
| `DEBUG_MODE` | `0` | `1` | no | Adds `DEBUG <code>` to presence |
| `PUSH_CODE` / `BOT_VERSION` | — | — | no | Overrides the version label |
| `LOCAL_DB_PATH` | — | `database-test.db` | no | Local SQLite only, when Turso is unset |

Validate any environment before starting the bot:

```bash
python scripts/preflight.py
```

It exits non-zero when something blocking is wrong (missing token,
unreachable database, missing `libsql_experimental`) and warns about
non-blocking gaps (no admin auth, no `EXPECTED_GUILD_ID`, local SQLite on
stable).

---

## 2. Turso databases

Create one database per environment and keep the tokens separate.

```bash
# one-time login
turso auth login

# create both databases
turso db create dummydreams-stable
turso db create dummydreams-test

# connection URLs
turso db show dummydreams-stable --url
turso db show dummydreams-test   --url

# auth tokens (per database)
turso db tokens create dummydreams-stable
turso db tokens create dummydreams-test
```

The schema is created automatically by `init_db()` on the first start, so
a brand-new empty database is fine — no migration step is needed.

Verify the token quickly:

```bash
turso db shell dummydreams-test "SELECT COUNT(*) FROM sqlite_master;"
```

Optional: copy production data into the test database for realistic
testing.

```bash
turso db dump dummydreams-stable > stable-backup.sql
turso db shell dummydreams-test < stable-backup.sql
```

Never point the test bot at the stable database. `scripts/preflight.py`
prints the environment and database host so you can confirm.

---

## 3. Render deployment (blueprint)

`render.yaml` in the repo root defines both services. The `staging` branch
is the pre-production deployment target; `main` remains the stable target.
Apply the reviewed Blueprint plan in Render after confirming the existing
service mappings and environment-variable requirements.

What the blueprint creates:

| Service | Branch | Plan | Health check |
|---|---|---|---|
| `dummydreams-discord-bot` | `main` | free | `/health` |
| `dummydreams-test` | `staging` | free | `/health` |

Render asks for the `sync: false` secrets at creation time. Fill the
stable service with stable values and the test service with test values.

Important:

- The existing stable service currently uses the free plan. Free instances
  sleep after inactivity, which interrupts the Discord gateway and TikTok
  observer. This Blueprint preserves the current plan and does not introduce
  a billing upgrade; move to an always-on paid plan only after explicit cost
  approval.
- Python version comes from `.python-version` (`3.11.9`).
- Do not set `PORT` manually; Render injects it.
- `libsql-experimental` may need build tools on some images. If the build
  fails, add `cmake`/`build-essential` to the build command or pin a
  version with a prebuilt wheel.
- Auto-deploy is off for the test service: pushing to `staging` does not
  trigger a deploy. The test service is kept stopped between validation
  runs. To validate changes, trigger a manual deploy from the Render dashboard
  and stop it again afterwards. Pushing/merging to `main` updates only the
  stable service.

Health check:

```bash
curl -s https://dummydreams-stable.onrender.com/health
# {"db":true,"bot_ready":true,"bot_user":"...","env":"stable","live_tracked":0,"ok":true}
```

### Free plan + UptimeRobot (keep-alive)

Render free instances spin down after ~15 minutes without HTTP traffic.
An external monitor that requests `/health` every 5 minutes keeps the
instance (and therefore the bot) awake.

1. UptimeRobot → **Add New Monitor**
   - Monitor Type: **HTTP(s)**
   - URL: `https://<service>.onrender.com/health`
   - Monitoring Interval: **5 minutes** (free plan minimum)
   - Method: GET, expected status 200
2. Add a second check for the bot itself:
   - Monitor Type: **Keyword**
   - URL: the same `/health`
   - Keyword: `"bot_ready":true`
   - Alert when keyword **not exists**

   This catches the case where the web process answers but the Discord
   gateway is disconnected (a plain 200 would look healthy anyway).

Limits you must respect on the free plan:

- **750 instance-hours/month per workspace.** One always-on service is
  ~730 hours, so only **one** free service can stay up 24/7. Two services
  left awake all month (~1460 hours) will be suspended until the next
  month.
- No SSH, no one-off jobs, no persistent disk: run `preflight.py` and any
  backup/dump locally, and keep all data in Turso.
- Deploys and platform restarts still happen; open sessions are suspended
  with the 10-minute grace window, so expect a short gap during redeploys.
- Cold start after a sleep takes tens of seconds, so the first monitor
  check may briefly report "down".

Practical split: **stable on an always-on paid plan**, **test on free +
UptimeRobot** (or test only when needed). Free + keep-alive is a
best-effort solution, not a guaranteed-uptime one.

---

## 4. Replit deployment

The current `.replit` uses `deploymentTarget = "autoscale"`. Autoscale
sleeps when there is no HTTP traffic, which stops the Discord connection
and the live observer — use a **Reserved VM** deployment for a bot that
must stay online:

```toml
[deployment]
deploymentTarget = "vm"
```

For two Repls (stable + test), give each Repl its own:

- Secrets: `DISCORD_TOKEN`, `TURSO_DATABASE_URL`, `TURSO_AUTH_TOKEN`,
  `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `EXPECTED_GUILD_ID`.
- `BOT_ENV` (`stable` / `test`).
- Run command: `python main.py`.

Keep the stable Repl on `main` and the test Repl on `staging`; pull and
restart the matching Repl after each push.

---

## 5. Local two-process development

Two copies of the repo, or one repo with two env files:

```bash
# terminal 1 — stable-like
cp .env.example .env.stable
# fill .env.stable, then:
set -a; . ./.env.stable; set +a
BOT_ENV=stable LOCAL_DB_PATH=database-stable.db PORT=8080 python main.py

# terminal 2 — test
cp .env.example .env.test
# fill .env.test, then:
set -a; . ./.env.test; set +a
BOT_ENV=test LOCAL_DB_PATH=database-test.db PORT=8081 python main.py
```

Always set `LOCAL_DB_PATH` when running two instances locally, otherwise
both share `database.db`.

---

## 6. Stable deployment (official server)

1. Checkout and update the stable branch:

   ```bash
   git checkout main
   git pull origin main
   ```

2. Configure environment variables for the **stable** bot, database and
   server. Set `BOT_ENV=stable`.
3. Run the preflight check:

   ```bash
   python scripts/preflight.py
   ```

4. Start the bot:

   ```bash
   python main.py
   ```

5. In the official Discord server, as an admin:
   - `/set_verified_role @Verified` — set the verification role.
   - `/setup_verification` — post the TikTok verification panel.
   - `/welcome-setup` — post the welcome + rules message in `#rules`.
6. Verify in the admin panel that settings point to the official
   channels/roles (Bot Settings, announcement channels, role tiers).

---

## 7. Test deployment (test server)

1. Checkout the staging branch:

   ```bash
   git checkout staging
   git pull origin staging
   ```

2. Configure environment variables for the **test** bot, database and
   server. Set `BOT_ENV=test`.
3. Run `python scripts/preflight.py` and confirm it reports `test`.
4. Start the bot in a separate process/instance:

   ```bash
   python main.py
   ```

5. In the test server, run the same admin commands to validate changes.

Because the token, database, and server are separate, changes made while
testing cannot affect the stable deployment. Keep `staging` as the shared
integration branch; do not reuse the `test/*` topic-branch namespace for it.

---

## 8. Development workflow

1. Switch to the staging branch:

   ```bash
   git checkout staging
   ```

2. Make and commit changes.
3. Push and deploy to the test instance.
4. Validate end-to-end:
   - `/welcome-setup` posts the rules message.
   - Verification (bio / live code / live greeting) succeeds.
   - The verified role is granted immediately.
   - Announcements, leaderboard, sessions, and analytics work.
5. Promote to stable:

   ```bash
   git checkout main
   git merge --no-ff staging
   git push origin main
   ```

6. Deploy `main` to the stable instance.

Optional: tag stable releases.

```bash
git tag -a v1.0.0 -m "Stable release v1.0.0"
git push origin v1.0.0
```

---

## 9. Health and operations

- `GET /health` returns JSON with database status, Discord readiness, and
  tracked live count. Returns HTTP 503 if the database check fails.
  - `ok` / `db` — database reachable
  - `bot_ready` — Discord gateway connected (use for monitor keyword checks)
  - `bot_user`, `env`, `live_tracked` — diagnostics
- `python scripts/preflight.py` validates configuration without touching
  data.
- The admin panel is served with `waitress` when installed, otherwise with
  Flask's development server.
- Watch logs for:
  - `[Discord] Bot logged in as ... (env=...)` — confirms which deployment
  - `[Role Error]` — role permission/hierarchy problems
  - `[Verification]` — verification and auto-grant outcomes
  - `[Analytics] ... failed` — analytics query failures
  - `WARNING: connected guilds ...` — wrong `EXPECTED_GUILD_ID`

---

## 10. Chatbot (Ollama di laptop, bot di Render)

Bot bisa membalas seperti chatbot dengan memanggil **Ollama**. Inferensi lokal di laptop **tidak kena biaya API per token**. Koneksi Render (cloud) → laptop (WiFi) bisa dibuat **gratis** lewat Cloudflare Tunnel, tapi Render-nya sendiri tetap mengikuti batasan paket (free sleep / 750 jam) kecuali pakai paket always-on.

### 10.1 Siapkan Ollama di laptop

```bash
# install Ollama (lihat https://ollama.com), lalu jalankan
ollama serve
ollama pull llama3.1   # atau model lain
```

Cek lokal: `curl http://localhost:11434/api/tags`

### 10.2 Expose ke internet (Cloudflare Tunnel, gratis)

Jalankan di laptop yang sama:

```bash
# install cloudflared, lalu quick tunnel (tanpa akun, URL sementara):
cloudflared tunnel --url http://localhost:11434
```

Catat URL HTTPS yang diberikan (mis. `https://xxx.trycloudflare.com`). Itu adalah `OLLAMA_BASE_URL` yang diisi di Render.

Catatan:
- Quick tunnel memberi URL **sementara** (berubah saat restart). Untuk URL tetap, buat named tunnel dengan akun Cloudflare (tetap gratis).
- **Amankan endpoint:** siapa pun yang tahu URL bisa memanggil modelmu. Gunakan Cloudflare Access/service token, atau set `LLM_API_KEY` dan pasang reverse proxy di depan Ollama yang memvalidasi `Authorization: Bearer <key>`. Jangan biarkan terbuka tanpa proteksi.

### 10.3 Environment variable

Di Render (atau `.env` lokal):

```env
OLLAMA_BASE_URL=https://xxx.trycloudflare.com
OLLAMA_MODEL=llama3.1
LLM_API_KEY=                 # opsional, untuk proteksi tunnel
CHATBOT_SYSTEM_PROMPT=       # opsional
CHATBOT_MAX_HISTORY=10
CHATBOT_TIMEOUT_SECONDS=90
CHATBOT_COOLDOWN_SECONDS=3
```

Chatbot aktif otomatis bila `OLLAMA_BASE_URL` dan `OLLAMA_MODEL` terisi. Set `CHATBOT_ENABLED=0` untuk mematikan.

### 10.4 Cara pakai di Discord

- **Server:** mention bot (`@Bot pesan`) atau **reply** ke pesan bot.
- **DM:** kirim pesan langsung ke bot.
- Perintah `!` dan slash command tetap berfungsi. Riwayat percakapan disimpan per-channel (in-memory, reset saat bot restart).

### 10.5 Batasan

- Laptop + WiFi + tunnel harus aktif; jika mati, bot akan diam (timeout) saat dipanggil.
- Latensi lebih tinggi (Render ↔ internet ↔ laptop).
- Butuh **Message Content Intent** aktif di Developer Portal (sudah dipakai bot ini) dan bot punya izin baca/kirim pesan di channel.

---

## 11. Checklist before going live

- [ ] Separate Discord bot and token for stable.
- [ ] Separate Turso database (no shared data with test).
- [ ] `BOT_ENV=stable` and `EXPECTED_GUILD_ID` set to the official server.
- [ ] `python scripts/preflight.py` passes on both deployments.
- [ ] Hosting plan always-on (not autoscale/free-sleep).
- [ ] `ADMIN_USERNAME`/`ADMIN_PASSWORD` enabled; panel behind HTTPS/VPN.
- [ ] Verified role configured and bot role above it, with **Manage Roles**.
- [ ] `/setup_verification` panel posted in the verification channel.
- [ ] `/welcome-setup` posted in `#rules`.
- [ ] Announcement/leaderboard channels configured.
- [ ] End-to-end verification tested with a real account.
- [ ] Uptime monitor on `/health`, with a keyword alert for `"bot_ready":true`.
- [ ] Backups of the production database configured.
- [ ] Secrets rotated if they were ever shared.
- [ ] (Opsional) Jika chatbot aktif: tunnel aman, `OLLAMA_BASE_URL`/`OLLAMA_MODEL` terisi, dan laptop selalu-on saat dipakai.

---

## 12. Coin-only verification ("role murni")

Admin panel → **Bot Settings → 🔓 Coin-only Verification**.

| Setting | Default | Meaning |
|---|---|---|
| `coin_only_verification_enabled` | `0` | When on, a member who claims a TikTok username is linked **without ownership proof** if that account already has at least the minimum coins. |
| `coin_only_min_coins` | `100` | Minimum total coins on the claimed TikTok account. Recommended: 100. |

Behaviour when the toggle is on and the claimed account meets the threshold:

1. `user_mappings` is created right away.
2. Verified role + coin tier roles are granted on every server the bot is in.
3. `discord_verification_status` is saved and an `[Coin-only]` line is written to the activity log.
4. Accounts that are already claimed by another Discord user are still rejected.
5. Accounts below the threshold keep the normal bio / live-chat verification flow.

### Pros

- Zero friction: a supporter gets the role in the same minute they click Verify.
- No waiting for the host to be live, no bio editing, fewer support tickets.
- Works while the bot is offline from TikTok (no live chat listener needed).
- Conversions and retention improve because access is immediate.

### Cons

- **No proof of ownership.** Anyone who knows a supporter's TikTok username can claim it
  before the real owner does and take their roles, tier, and standing.
- The data becomes untrustworthy: `user_mappings` may point to the wrong person, analytics
  per viewer/host can be attributed to the wrong Discord account.
- Tier roles and future rewards (giveaways, resets) are granted to a possibly wrong account.
- Reversing a bad claim is manual: unclaim in the admin panel now revokes verified + tier
  roles, but the real owner must still re-verify.
- A low threshold makes impersonation cheap. Keep it ≥ 100 coins and change it whenever
  gift activity spikes.

### Revoking on unclaim

Both paths now strip Discord roles, not just the database row:

- Admin panel → Verifications → **Unclaim** (`/admin/unclaim-user/<discord_id>`).
- Discord `/unclaim @member` and `!unclaim @member`.

They remove the verified role **and** every role listed in `role_tiers` (reset and permanent
groups) across all guilds, delete `user_mappings` + `discord_verification_status`, and log the
result to the activity log. If the bot is not running (Flask-only process) the link is still
removed and the panel shows a warning that roles could not be revoked.

### Verification click timeout

Every **Verify Bio** / **Verify via Live Greeting** click now runs behind a hard time
limit. If TikTok or the database takes longer than the limit, the bot stops waiting,
keeps the buttons usable, and answers with a "⏱️ Verification Timed Out" embed instead
of leaving the member on a spinner.

| Setting | Default | Meaning |
|---|---|---|
| `verification_click_timeout_seconds` | `45` | Max seconds one verification click may wait for TikTok/DB work. Clamped to 5–120. |

Change it in Admin panel → **🔓 Coin-only Verification → Verification click timeout**.
Timeout events are logged as `[Verify] <step> timed out after Xs (limit Ys)` and reach
the error channel like any other WARNING. A value that is too low cuts off slow TikTok
responses; 45 s is a safe default.

## 13. Diagnostics and logging

Every process writes to `logs/bot.log` from the moment `main.py` starts. The file is
rotated at 10 MB with 4 backups (`bot.log.1` … `bot.log.4`); stdout/stderr are mirrored
there too, so existing `print()` diagnostics from `observer.py`, Flask, waitress and
discord.py are included. Lines look like:

```
2026-11-17 12:00:01 | INFO | bot.main | [Gateway] application_command received command=verify lag=0.12s user=... guild=... channel=...
2026-11-17 12:00:01 | INFO | bot.web  | HTTP -> GET /admin/data?page=2 ip=... ua='Mozilla/5.0'
2026-11-17 12:00:01 | INFO | bot.web  | HTTP <- GET /admin/data status=200 duration=41.2ms bytes=18233 ip=... req=4f2c1a8b9d01
```

What is recorded:

- **Startup**: env, build version, Python/platform, pid, cwd, DB backend/host (token is
  redacted), expected guild, admin-auth on/off, error channel, and a snapshot of every
  important setting (verification mode, coin-only threshold, live/leaderboard flags,
  role tiers count, announcement/allowed channels).
- **Discord**: connected guilds, intents, latency, interactions (type, command,
  `custom_id`, gateway lag, user, guild, channel), slash-command completion and failures,
  prefix-command start/end with duration, denied commands, uncaught event errors.
- **HTTP**: every admin/API request with method, path, status, duration, size, client IP,
  user agent, and a per-request `X-Request-Id`; 4xx are WARNING, 5xx are ERROR.
- **Discord HTTP**: non-GET calls (role edits, messages, DMs) at INFO; slow calls
  (≥2 s), 4xx/5xx and network exceptions at WARNING/ERROR. Webhook tokens are redacted.
- **Activity**: every `log_activity_event` entry (gifts, comments, sessions, host
  connect/disconnect, verification attempts, admin actions) including the actor.
- **Safety nets**: uncaught Python exceptions, thread exceptions, unhandled asyncio task
  exceptions, and an interaction watchdog that warns at ~2.2 s if an interaction was
  never acknowledged (the direct cause of “didn't respond in time”).

WARNING and ERROR records are queued and posted by the bot to
`LOG_ERROR_CHANNEL_ID` (default `1572123726839947305`) with source, time, message and
traceback. Each message also carries the context of the task that logged it, so it is
readable without digging through the bot log:

````text
🚨 **WARNING** · `stable` · `9e3e601`
**Source:** Discord bot (`bot.main`) · **Time:** 2026-11-17 07:21:54
**Who:** budi#1234 (Budi)
**User ID:** 987654321012345678
**TikTok:** @clarissadreams
**Guild:** Dummy Dreams
**Channel:** verification
**Button:** verify_low_bio

```
[Interaction Timeout Risk] ... was not acknowledged after ~2.2s
```
````

Context fields are bound automatically: interactions/commands add Who, User ID, Guild,
Channel and Command/Button; verification flows add TikTok; live observers add Host;
admin panel requests add Method, Path, IP, Admin user and Request ID. Identical messages are
collapsed for 180 s and the channel is capped at 12 messages/minute so an error storm cannot
flood it. Each notification is a separate message (never a truncated combined block).
Notifications resume automatically once the bot is connected; messages raised while offline
stay queued.

### `/log`

`/log` is administrator-only and ephemeral (only the caller sees it):

| Option | Default | Meaning |
| --- | --- | --- |
| `lines` | 300 | How many recent lines (1–3000). |
| `level` | `all` | `all`, `info`, `warning`, or `error` (error also matches traceback/failed/timeout/gagal). |
| `search` | – | Only lines containing this text. |

Small results are shown in a code block; larger ones are sent as a downloadable `.txt`
file. Use it **before** restarting the service: on Render the filesystem is ephemeral,
so `logs/` disappears on deploy/restart. Errors already posted to the error channel
remain in Discord permanently.

### Troubleshooting an interaction timeout

1. Open `/log level:error` and look for `[Interaction Timeout Risk]`, `[Interaction Lag]`,
   `[Gateway]`, `[Discord] CRITICAL`, `[Slash] FAILED`, or `[Command] FAILED`.
2. If there is **no** `[Gateway]` line for the click, the interaction never reached this
   process: bot offline/sleeping, wrong token/app, or an **Interactions Endpoint URL** is
   set in the Developer Portal (the bot logs `[Discord] CRITICAL` for this on startup).
   On Render's free plan the service shuts down after ~15 minutes without HTTP traffic
   (the Discord gateway alone does not count), so the bot is gone until something wakes
   it. `main.py` now pings `$RENDER_EXTERNAL_URL/health` every 10 minutes while running
   (`[KeepAlive]` lines); keep an external uptime monitor on `/health` as backup.
3. If `[Gateway] ... lag=1.5s+`, the event loop was busy; check the surrounding lines for
   synchronous DB work, huge leaderboard queries, or Discord HTTP retries. `[EventLoop]
   blocked ~Xs` lines show the size of the stall (≥2.5 s is posted to the error channel,
   smaller stalls stay in the file at INFO). Any synchronous Turso write on the event
   loop is a bug: DB calls must run through `asyncio.to_thread` or `queue_setting`.
   `[EventLoop Stack] main thread blocked ~Xs` is written by a separate watchdog thread
   and prints the **exact Python stack** that froze the loop — use the innermost frame
   to find the blocking call. Note that raw `print()` output is now queued: before this
   change, Render stdout backpressure from live-observer/gift prints could block the
   loop for several seconds and cause missed interaction ACKs.
   Two real blockers this watchdog caught and that are now fixed: `db.get_setting`
   cold misses spawned one `threading.Thread` per key (`Thread.start()` blocked 2–3 s;
   now a single `settings-refresh` worker is fed through a queue), and
   `TikTokLiveClient(...)` loaded the certifi CA bundle synchronously on every observer
   retry (`ssl.create_default_context`; now built inside `asyncio.to_thread`). If
   `[EventLoop Stack]` shows a new innermost frame, that frame is the next blocker to fix.
   Activity-log rows are written in ~0.75 s batches, and a write that cannot take the
   global write lock within 30 s fails with `Database write lock busy` instead of
   stalling every other write (including verification clicks) behind a stuck Turso
   socket.
4. When a verification button is clicked, `[Verify] <method>: acknowledged in X.XXs`
   confirms the handler ran and when the ACK was sent. If that line is missing, the
   callback never ran. One cause bit us on discord.py 2.7: a `View` built **outside the
   running event loop** (for example inside `asyncio.to_thread`) has no dispatch future,
   so `ViewStore` silently drops every click — Discord sees the ACK, no handler runs, no
   error is logged, and the member keeps seeing a loading state. `build_verification_start`
   now returns a plain dict and `build_start_view` constructs the view on the loop;
   persistent views are registered in `main()`/`on_ready`, never at import. `[Verify]
   <View> was created outside the event loop` means a new code path reintroduced this. If X.XX is near 3 s,
   the ACK was too late and Discord shows "didn't respond in time" even though the
   handler continues. `[Interaction Rescue] <custom_id> was not acknowledged in time;
   sent a defer at Xs` means the safety net answered for a slow handler. Known
   long-running verification buttons are now pre-acknowledged in `on_interaction`
   (`pre-acknowledged in on_interaction`), and the rescue fires at 1.5 s instead of
   2.2 s, so a loop stall after delivery no longer consumes the whole 3 s window.
5. If `[Gateway]` shows a legacy 32-hex `custom_id`, the click came from a DM created
   before the persistent-view update; the fallback re-sends a fresh verification menu.
6. If the member sees **⏱️ Verification Timed Out**, the click ran longer than
   `verification_click_timeout_seconds` (default 45 s). Raise it in the admin panel if
   TikTok is routinely slow, and check `/log search:"[Verify]"` for the timed-out step.
   After the ACK the panel switches to **⏳ Working…** so a slow click is visibly alive,
   and every button has a hard deadline (`[Verify] <custom_id> exceeded the Ns click
   budget`) that replaces the loading state with the timeout notice. A spinner that
   never resolves therefore means the deployed commit predates these guards, or the
   button is the first panel button whose handler never ran (check `[Gateway]`).
7. Check the error channel for the matching ERROR/traceback. Send the `/log` file back
   for analysis rather than only a screenshot.
8. `UserNotFoundError: ... not capable of going LIVE ... / does not exist` is not a bot
   failure: that TikTok handle cannot go live (never live, wrong spelling, or deleted).
   It is no longer paged as an error — the observer records a `system` note once per
   10 minutes, marks the host `unavailable`, and polls it every 5 minutes. Other
   identical observer errors are paged once per 15 minutes instead of every retry.
