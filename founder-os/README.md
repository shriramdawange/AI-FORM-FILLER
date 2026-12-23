# Founder OS — Your Personal Chief of Staff

> **One assistant. One memory. One place to manage your entire life.**
> A local-first AI Founder Operating System that knows your background, business,
> decisions, learning and commitments — plans your day, tracks your goals,
> follows up when you fall behind, and helps you execute. Think JARVIS, but
> personal, private, and built around *you*.

This README is the **final, refined idea** for the product. The working MVP
described in [Build status](#build-status--what-works-today) is already in
this folder; everything else is the roadmap to the full vision.

---

## 1. The problem this solves

A normal chatbot forgets you between conversations. A normal to-do app has
data but no intelligence. A normal calendar shows time but understands nothing.

You end up juggling — across your head, notebooks, and five apps:

- **Company work** — projects, clients, product decisions (GenSolutions, BFO,
  ACASPARK, and everything you build next)
- **Learning** — courses, research papers, skills, gaps
- **Personal goals** — health, growth, long-term plans
- **Daily execution** — today's tasks, deadlines, commitments
- **Context** — *why* a decision was made, what you tried, what worked

**Founder OS unifies all of it into one memory and one intelligence** whose
only job is to increase your output, decision quality, learning speed, and
follow-through — and to stop time being wasted on things that don't move
your goals.

## 2. What it does (the 10 core jobs of the MVP → full vision)

| # | Job | In practice |
|---|-----|-------------|
| 1 | **Talk** | Chat naturally ("Plan my tomorrow around BFO + paper reading") — answered by your local model |
| 2 | **Remember** | "Remember: I decided to pause X because Y" → stored, categorised, searchable forever |
| 3 | **Recall** | Weeks later: "What did I decide about billing?" → retrieved from memory with semantic + keyword search |
| 4 | **Manage projects** | Company/projects with status, milestones, linked tasks and decisions |
| 5 | **Track goals** | Long-term goals broken into milestones, progress % updated by your own reports |
| 6 | **Run tasks** | Create / complete / reschedule tasks with priority, deadline, estimates |
| 7 | **Plan the day** | Realistic time-blocked schedule built from deadlines, priorities, calendar and energy — by a *deterministic scheduler*, not the LLM guessing |
| 8 | **Track learning** | Log study/research sessions; see streaks, hours, skill progress, gaps |
| 9 | **Remind & follow up** | Scheduled reminders; overdue/stalled work-detection; gentle follow-up questions |
| 10 | **Review** | Weekly progress report: what moved, what slipped, what to do next week |

The full vision adds proactive behaviour: the assistant notices *on its own*
that a goal has had no update in 3 days, a task is overdue, or a week had no
learning — and acts before you ask.

## 3. Locked architecture decisions

| Decision | Choice | Why |
|---|---|---|
| Access | **Web dashboard, fully mobile-responsive** (works like a phone app) | SeeCommand Center on phone between meetings, deep work on desktop |
| Privacy / deployment | **Hybrid** — Qwen3:4B runs locally on your laptop via Ollama; memory/DB in cloud Supabase | Private reasoning at home, data available everywhere, reminders can fire even when the laptop is off* |
| Main LLM | **Qwen3:4B via Ollama** (local default) | Already on your machine, free, private, tool-capable |
| Cloud model | Optional OpenAI-compatible fallback (any cloud model) via env vars | Use when laptop is off or for heavy tasks; never required |
| Embeddings | **BGE-M3 (1024-dim, multilingual)** via Ollama `/api/embed` | English + Hindi/Marathi-friendly, local, no API cost |
| Backend | **Python + FastAPI** | Agent logic, scheduler, workers |
| Agent orchestration | LangGraph-style node pipeline: `retrieve → decide → act → verify → reply` (LangGraph adapter in Phase 4) | Stateful, inspectable workflows; every action is logged |
| Database | **Supabase PostgreSQL + pgvector** | Structured truth (tasks/goals/plans) + vector memory in one DB |
| Memory search | **Hybrid search** — semantic (vector) + keyword (FTS) fused with Reciprocal Rank Fusion | Exact names/codes *and* meaning both work |
| Scheduling | **Supabase Cron/pg_cron triggers + a small worker** that polls the job queue | Cloud can wake reminders anytime; AI actions run when your laptop worker is up |

\* Honest constraint: if your laptop is off, cloud cron can still fire a
*pre-written* reminder/notification, but Qwen reasoning needs the laptop (or
a configured cloud model). The design never pretends otherwise.

## 4. System architecture

```mermaid
flowchart TB
    U["👤 You — Web / Mobile"] --> FE["Next.js-style Web App<br/>(this MVP: responsive frontend)"]
    FE -->|"REST + chat"| BE["FastAPI Backend<br/>(your laptop)"]
    subgraph LAP["💻 Your laptop"]
        BE --> AG["Agent Orchestrator<br/>retrieve → decide → act → verify"]
        AG --> LLM["Qwen3:4B<br/>via Ollama"]
        AG --> EMB["BGE-M3 Embeddings<br/>via Ollama"]
        AG --> SCH["Deterministic Scheduler<br/>time-blocks, conflicts, deadlines"]
        WK["Worker<br/>reminders · follow-ups · weekly review"] --> AG
    end
    AG -->|"structured data + vectors"| SB[("Supabase<br/>PostgreSQL + pgvector")]
    SB --> CRON["pg_cron / scheduled jobs"]
    CRON --> NOTI["Telegram / Web Push<br/>(Phase 5)"]
    AG --> TOOLS["Controlled Tool Registry<br/>human approval for sensitive actions"]
```

## 5. The Smart Memory Engine (the heart of the product)

We **never** dump raw chats into a vector DB and call it memory. Memory has
types, each with its own storage and retrieval rules:

| Memory type | Examples | Stored as |
|---|---|---|
| **Personal** | Background, preferences, routine, strengths, commitments | Profile + memory items |
| **Business** | GenSolutions/BFO/ACASPARK context, decisions + *why*, roadmaps, clients | Projects + decision memories |
| **Learning** | Skills being learned, papers read, courses, knowledge gaps | Learning logs + memories |
| **Operational** | Pending tasks, deadlines, open loops, last progress update | Structured tables (source of truth) |

**Key principle:** goals, tasks, schedules and project status live in
*structured* tables — the database is always the truth. Vectors are only for
*understanding meaning* when retrieving context. The LLM never invents a
deadline it didn't read from the DB.

### How recall works

1. Your message is embedded with BGE-M3 (1024-dim).
2. Supabase `hybrid_search()` runs **semantic** search (pgvector cosine) and
   **keyword** search (full-text) in parallel.
3. Results are fused with **Reciprocal Rank Fusion** (RRF) so exact names
   like "BFO billing module" and related meaning both rank correctly.
4. Top memories are injected into the prompt as cited context. The agent
   answers from *your* history first, general knowledge second.

Supabase documents this pattern as combining tsvector keyword search with
pgvector semantic search via RRF — see
[Hybrid search | Supabase Docs](https://supabase.com/docs/guides/ai/hybrid-search).

## 6. The agent: one brain, many specialists

Separate *nodes/workflows* powered by the same Qwen3:4B (no extra LLMs needed):

| Specialist | Responsibility |
|---|---|
| Personal Assistant | Understands requests, conversational front door |
| Memory Agent | Saves/recalls personal, business, learning memories |
| Daily Planner | Builds/adjusts your time-blocked day |
| Goal Manager | Tracks goals, milestones, progress, stall detection |
| Learning Coach | Organises study/research, spots gaps, suggests next session |
| Project Manager | Tracks business projects, decisions, linked work |
| Follow-up Manager | Finds overdue tasks, stalled goals, ageing commitments |
| Review Agent | Daily check-in prompts + weekly progress report |

### Controlled tools (the agent can only do these — nothing else)

```
remember_information      search_personal_memory
create_goal / update_goal_progress     create_project
create_task / complete_task / reschedule_task
generate_daily_plan       create_reminder
record_learning_session   generate_weekly_review
send_notification (Phase 5)
```

Guardrails, always:

- **Validation** — every tool input is schema-checked before execution.
- **Approval** — sending email/messages, deleting records, or publishing
  always requires your explicit confirmation. The MVP has no such tools at all.
- **Logging** — every agent action lands in `action_logs` with inputs/outputs.
- **Verification** — after acting, state is re-read from the DB before the
  agent claims success.
- **No unrestricted access** — the model never gets shell, raw SQL, or account access.

### "Plan my tomorrow" — how it really works

> *"Tomorrow I have to work on BFO, study AI, read one research paper and
> finish pending tasks."*

1. Agent intent = `generate_daily_plan`; retrieves active goals, pending
   tasks/deadlines, calendar constraints, your working hours & routine.
2. **Deterministic scheduler** (code, not LLM) sorts by deadline × priority,
   allocates your `estimate_minutes`, fits blocks into working hours,
   inserts learning + review blocks and buffers, and flags what *doesn't
   fit* instead of silently dropping it.
3. Qwen explains the plan in human language and asks before changing
   anything important. Schedule is saved; reminders are queued.

This split — *LLM interprets & explains, code calculates* — is what makes
the output dependable instead of plausible-but-wrong.

## 7. Proactive intelligence (what makes it a Chief of Staff, not a chatbot)

```
Mon  Goal created        "Finish the BFO billing module"
Tue  Progress tracked    You report 40% — stored with timestamp
Wed  Stall detected      No update in 48h → follow-up: "Blocked on anything?"
Thu  Re-plan suggested   Remaining work re-blocked around today's reality
Fri  Weekly review       Report generated: done / slipped / learned / next
```

A scheduler/worker makes this real: overdue scans, reminder firing,
end-of-day check-in, Monday weekly review. Cloud cron enqueues jobs;
your laptop worker executes AI jobs and sends notifications.

## 8. The app experience

Premium dark UI, mobile-first responsive (bottom navigation on phone):

| Screen | What you see |
|---|---|
| **Command Center** | Today's plan, Top-3 priorities, overdue alerts, goal progress, learning streak, focus score |
| **AI Assistant** | Chat that *acts*: plan my day, add task, remember this, what's pending |
| **Tasks** | Today/upcoming/completed, priority, deadlines, one-tap complete |
| **Goals & Projects** | Milestones, progress bars, project status & linked work |
| **My Schedule** | Time-blocked today/week view |
| **Learning Hub** | Sessions, hours, streaks, skills in progress |
| **My Memory** | Everything the assistant knows about you — browse, add, search, delete |
| **Reports** | Weekly review: output, learning, slippage, insights |
| **Automations** | Reminders & recurring rules (Phase 5) |
| **Settings** | Profile, routine/working hours, model & notification settings |

## 9. Data model (Supabase)

Structured tables (source of truth) — see
[`supabase/migrations/0001_founder_os.sql`](supabase/migrations/0001_founder_os.sql):

`user_profiles` · `memory_items` · `memory_chunks` (vector 1024 + tsvector) ·
`conversations`/`messages` · `projects` · `goals` · `milestones` · `tasks` ·
`daily_plans` · `plan_blocks` · `learning_logs` · `reminders` ·
`automation_rules` · `action_logs` · `jobs` (worker queue)

Escape-prefix `fos_` is used in the SQL migration so this can coexist with
the AI-Form-Filler tables in the same project. RLS is enabled with **no
public policies** — only your backend (secret key) accesses data, matching
this repo's existing security pattern.

## 10. Build status — what works today

Built and runnable in this repo (`founder-os/`), **without** needing Ollama
or Supabase keys (it degrades gracefully, then upgrades when you add them):

- ✅ **FastAPI backend** — chat agent, tasks/goals/projects/memory/learning/
  reminders CRUD, dashboard state, weekly report, worker tick
- ✅ **Agent pipeline** — intent detection (rules + LLM JSON when Qwen is
  online), context retrieval from memory, tool execution, action logging
- ✅ **Deterministic daily planner** — deadline/priority ordering, working
  hours, learning + review blocks, overflow reporting
- ✅ **Memory engine** — BGE-M3 embeddings via Ollama when available;
  deterministic local fallback embeddings offline; keyword+vector ranking;
  works fully offline for demo/dev
- ✅ **Local-first store** — SQLite on your machine by default; flip
  `SUPABASE_URL` + `SUPABASE_SECRET_KEY` to run on Supabase cloud
- ✅ **Mobile-responsive web app** — Command Center, Assistant, Tasks,
  Goals/Projects, Memory, Learning, Reports; demo-data seeding included
- ✅ **Supabase schema migration** — full `fos_*` schema, pgvector index,
  `hybrid_search` RPC (RRF), RLS locked down. **Applied live** to the
  `ai-form-filler` project (14 tables + calendar events table)
- ✅ **Production hardening** — optional API-key auth (`FOUNDER_API_KEY`),
  chat rate-limiting, security headers, request-id JSON logging, CORS
  allowlist, `/api/health` deep status
- ✅ **Notifications** — Telegram Bot API + generic webhook
  (`TELEGRAM_*`, `NOTIFY_WEBHOOK_URL`); test-send from Settings
- ✅ **Calendar-aware planning** — import .ics (Google/Apple/Outlook export)
  or sync a feed URL; the scheduler never places work over busy blocks and
  splits long tasks into 50-minute pomodoros
- ✅ **Automations worker** — background thread runs morning plan, overdue
  scan, weekly review, reminder firing and throttled follow-ups; manageable
  in the Automations tab; also drivable by external cron (`/api/worker/tick`)
- ✅ **Backup & portability** — DB file backup download, full JSON
  export/import (SQLite ⇄ Supabase), `scripts/backup.py` for scheduled backups
- ✅ **PWA mobile app** — installable, offline app-shell, bottom navigation
- ✅ **Deployment kit** — `Dockerfile`, `docker-compose.yml` (backend +
  Ollama + optional Caddy HTTPS), CI workflow, [`DEPLOYMENT.md`](DEPLOYMENT.md)
- ✅ **19 automated tests** passing (CI on GitHub Actions)
- ⬜ Native Google Calendar/Gmail OAuth (ICS import/sync covers calendars today)
- ⬜ Multi-user accounts (single-user by design; API-key protects the one user)

### Run it

```bash
# 0. Models (once, on your laptop)
ollama pull qwen3:4b
ollama pull bge-m3

# 1. Backend + web app (single process)
cd founder-os/backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp ../.env.example ../.env                            # optional: Supabase + cloud model keys
python main.py                                        # http://localhost:8000

# 2. Or with Supabase: put SUPABASE_URL + SUPABASE_SECRET_KEY in founder-os/.env
#    and apply supabase/migrations/*.sql in the SQL editor.

# Docker (backend + Ollama + optional HTTPS) -- see DEPLOYMENT.md
docker compose up -d --build
docker compose exec ollama ollama pull qwen3:4b
docker compose exec ollama ollama pull bge-m3
```

**Production:** set `FOUNDER_API_KEY` in `.env` (any value you invent, 32+ chars),
then paste it in the app under **Settings → Access key**. Add
`TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` (or `NOTIFY_WEBHOOK_URL`) for push
notifications, and `CALENDAR_ICS_URL` to sync a Google Calendar feed.
Full guide: [`DEPLOYMENT.md`](DEPLOYMENT.md) — topologies, security checklist,
backups, updates, troubleshooting.

No Ollama? The app still runs: rule-based agent + local embeddings.
No Supabase key? Data lives in a local SQLite file. Add keys when ready —
zero code change.

### Try saying to the assistant

```
Plan my day
Add task: Finish BFO billing module, high priority, due Friday
Create goal: Launch GenSolutions v2 by March, currently 20%
I studied LangGraph for 45 minutes today
Remember: I decided to pause feature X because users asked for Y first
What is pending?  ·  Complete the billing task  ·  Weekly review
```

## 11. Roadmap

| Phase | Scope | Status |
|---|---|---|
| 1 Foundation | Backend, Ollama connection, Supabase schema, web app | ✅ MVP done |
| 2 Memory | BGE-M3 ingestion, hybrid retrieval, category management | ✅ MVP done (cloud RPC ready) |
| 3 Management | Projects, goals, milestones, tasks, learning logs | ✅ MVP done |
| 4 Orchestration | Node pipeline, tool validation, action logs, approvals | ✅ MVP done · LangGraph adapter next |
| 5 Scheduling intelligence | Calendar sync, recurring rules, reminders → Telegram/push | 🔜 Next |
| 6 Proactive Founder Assistant | Auto follow-ups, stall detection, weekly insight engine | 🔜 Next |

## 12. Design principles (non-negotiables)

1. **Database is truth, LLM is judgement.** Numbers, dates and statuses come
   from the DB/scheduler, never from the model's imagination.
2. **Private by default.** Local model first; cloud model is opt-in per key.
3. **The agent acts, then proves it.** Every action is written, re-read, logged.
4. **Sensitive = approval.** No silent sends, deletes, or publishes. Ever.
5. **Works offline, upgrades online.** Laptop-first means Sunday-evening
   planning never depends on Wi-Fi or a credit card.
6. **Less time managing, more time building.** If a feature adds admin instead
   of removing it, it doesn't ship.

---

*Goal isn't an AI that remembers what you did. It's an AI that understands
what you're trying to achieve, knows what's pending, notices when you're
falling behind, and helps you move forward. 🚀*
