# Founder OS — Production Deployment Guide

Founder OS is a **single-user, local-first** system: a FastAPI backend (agent +
worker + web app in one process) backed by Supabase (cloud) or SQLite (local),
with Qwen3:4B + BGE-M3 running on your own machine via Ollama.

This guide takes it from "runs on my laptop" to a dependable production setup.

## Choose your topology

| Option | When | How |
|---|---|---|
| **A. Laptop + LAN/Tailscale (recommended start)** | Daily use, phone on same Wi-Fi or Tailscale mesh | Run locally (below) or via Docker Compose; reach it at `http://<laptop-ip>:8000` or your Tailscale hostname. No ports exposed to the internet |
| **B. VPS (always-on)** | You want reminders/plans even when the laptop is off, with a cloud model | Docker Compose + Caddy TLS profile on a small VPS. Set a cloud model key (Qwen won't run on a tiny VPS); local Ollama stays on your laptop as the primary when reachable |
| **C. PaaS (Fly.io/Render/Railway)** | Managed hosting | Deploy the `Dockerfile`. Note: local Ollama isn't available there — configure `CLOUD_LLM_*` and Supabase. The worker runs in-process |

> Vercel is **not** suitable on its own: Founder OS needs a persistent backend
> process (worker + scheduler) and, for the local-model setup, your machine.
> A static frontend pointed at the API is possible, but the Compose/VPS route
> is simpler and keeps everything together.

## Option A — laptop (5 minutes)

```bash
ollama pull qwen3:4b
ollama pull bge-m3
cd founder-os
cp .env.example .env        # set FOUNDER_API_KEY, Supabase keys, Telegram (optional)
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python main.py              # http://0.0.0.0:8000
```

Phone access: same Wi-Fi → `http://<your-laptop-LAN-IP>:8000`, then browser
menu → **Add to Home Screen** (installs as an app via the PWA manifest).
Best private option: install **Tailscale** on laptop + phone and use the
MagicDNS name — encrypted, no open ports.

## Option B — Docker Compose (laptop or VPS)

```bash
cd founder-os
cp .env.example .env        # fill in; SITE_ADDRESS=your.domain for TLS
docker compose up -d --build
docker compose exec ollama ollama pull qwen3:4b
docker compose exec ollama ollama pull bge-m3
docker compose ps           # backend healthy on :8000
```

Public HTTPS (VPS): point DNS at the host, then
`docker compose --profile tls up -d` — Caddy provisions a Let's Encrypt
certificate automatically and proxies to the backend.

Data persists in Docker volumes (`founder_data`, `ollama_data`) — model pulls
and the SQLite DB survive restarts.

## Configuration (`.env`)

| Variable | Purpose | Notes |
|---|---|---|
| `LLM_BASE_URL` / `LLM_MODEL` | Local Ollama | In Compose this is set to `http://ollama:11434` automatically |
| `EMBED_MODEL` | Embeddings model | `bge-m3` (1024-dim) |
| `CLOUD_LLM_*` | Optional cloud fallback | Used only when Ollama is unreachable |
| `SUPABASE_URL` + `SUPABASE_SECRET_KEY` | Cloud store | Apply `supabase/migrations/*.sql` first; empty = local SQLite |
| `FOUNDER_API_KEY` | **Production auth** | Generate below; paste in app Settings → Access key |
| `CORS_ORIGINS` | Allowed browser origins | Comma-separated; `"*"` only on trusted networks |
| `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID` | Push notifications | @BotFather → `/newbot`; chat id from @userinfobot |
| `NOTIFY_WEBHOOK_URL` | Alternative notifications | Any JSON webhook (ntfy, Slack, IFTTT) |
| `CALENDAR_ICS_URL` | Calendar feed sync | Google Calendar secret iCalendar address |
| `FOUNDER_TZ` | Timezone for calendar/plans | Default `Asia/Kolkata` |
| `WORKER_ENABLED`, `WORKER_INTERVAL_SEC` | Background worker | On by default |
| `RATE_LIMIT_PER_MIN` | Chat throttle per IP | Default 30 |

Generate an API key:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

## Security checklist

- [ ] `FOUNDER_API_KEY` set (required for anything reachable beyond localhost)
- [ ] `.env` never committed (covered by `.gitignore`; Docker build excludes it)
- [ ] Supabase tables: RLS enabled, no anon policies — only the backend secret key accesses data
- [ ] Prefer Tailscale/private network over public ports; if public, use the Caddy TLS profile
- [ ] Calendar ICS secret URL treated like a password (anyone with it can read your events)
- [ ] Backups scheduled (below)

## Backups & restore

- **SQLite (local/Compose default):** Settings → **Download DB backup**, or
  `python scripts/backup.py` (timestamped copies in `backups/`, keeps 14).
  Cron example: `0 3 * * * cd /path/to/founder-os && python3 scripts/backup.py >>/tmp/fos-backup.log 2>&1`
- **Supabase:** Settings → **Export all data (JSON)** gives a portable snapshot;
  **Import JSON** restores it (also works moving SQLite → Supabase).
- Restore a DB backup: stop the app, replace `founder_os.db`, restart.

## Updating

```bash
git pull
docker compose up -d --build     # Compose path
# or: pip install -r backend/requirements.txt && restart main.py
python -m pytest backend/tests/ -q   # sanity check (25+ tests)
```

New SQL migrations in `supabase/migrations/` are idempotent (`if not exists`) —
re-run them in the Supabase SQL editor after pulling.

## Health & operations

- `GET /api/health` — store reachability, model status, notification channels, auth/worker flags (no auth needed, reveals no data)
- Logs are single-line JSON to stdout (`docker compose logs -f backend`) with a request id per call (`X-Request-Id`)
- `POST /api/worker/tick` — run the reminder/automation pass manually (also how external cron can drive it)
- Automations (morning plan, overdue scan, weekly review) are managed in-app under **Automations**; each run is recorded in `action_logs`

## Troubleshooting

| Symptom | Fix |
|---|---|
| App says "offline mode (rules)" | Ollama not running or wrong `LLM_BASE_URL`; `curl localhost:11434/api/tags` should list `qwen3:4b`. In Compose, the backend overrides it to `http://ollama:11434` |
| 401 everywhere | Server has `FOUNDER_API_KEY` set — paste the same key in app Settings → Access key |
| Phone can't load the page | Same Wi-Fi/Tailscale; check laptop firewall allows port 8000; use the LAN IP, not `localhost` |
| Memories not semantic | BGE-M3 not pulled (`ollama pull bge-m3`) — offline fallback embeddings are keyword-based and labelled `hash-fallback` |
| No Telegram messages | Settings → Send test notification; verify token/chat id; bot must have been messaged once by you first |
