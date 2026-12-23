"""Founder OS backend (production): FastAPI API + web app + background worker.

Run:  python main.py   ->   http://0.0.0.0:8000
Hardening: optional API-key auth (FOUNDER_API_KEY), chat rate-limit,
security headers, request-id JSON logging, CORS allowlist. The background
worker (reminders/automations/follow-ups) runs in-process when
WORKER_ENABLED=1; it is idempotent, so external cron can also tick it.
"""
import logging
import sys
import threading
import time
import uuid
from collections import deque
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import config
import notify
from agent import Agent
from calendar_ics import parse_ics
from llm import Llm
from store import TABLES, LocalStore, make_store, new_id
from worker import Worker

logging.basicConfig(
    level=logging.INFO,
    format='{"ts":"%(asctime)s","logger":"%(name)s","level":"%(levelname)s","msg":"%(message)s"}',
)
log = logging.getLogger("founder_os")

app = FastAPI(title="Founder OS", docs_url="/api/docs", redoc_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS or ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

store = make_store()
llm = Llm()
agent = Agent(store, llm)
agent.ensure_profile()
worker = Worker(store, agent)
worker.ensure_defaults()


# ---------------- middleware: request id, security headers, auth ----------------

@app.middleware("http")
async def security_and_auth(request: Request, call_next):
    started = time.time()
    request_id = request.headers.get("X-Request-Id") or uuid.uuid4().hex[:12]
    path = request.url.path

    # API-key auth: protects everything under /api except the bare health probe.
    key = config.FOUNDER_API_KEY
    if key and path.startswith("/api/") and path != "/api/health":
        supplied = request.headers.get("X-API-Key") or request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        if supplied != key:
            return JSONResponse(
                {"detail": "missing or invalid API key (send X-API-Key)"},
                status_code=401,
                headers={"X-Request-Id": request_id},
            )

    response = await call_next(request)
    response.headers["X-Request-Id"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    log.info("%s %s -> %s (%.0fms)", request.method, path, response.status_code,
             (time.time() - started) * 1000)
    return response


# ---------------- chat rate limit (per IP, in-memory) ----------------

_chat_hits: dict[str, deque] = {}


def _rate_limited(ip: str) -> bool:
    limit = config.RATE_LIMIT_PER_MIN
    if limit <= 0:
        return False
    now = time.time()
    dq = _chat_hits.setdefault(ip, deque())
    while dq and dq[0] < now - 60:
        dq.popleft()
    if len(dq) >= limit:
        return True
    dq.append(now)
    return False


# ---------------- request models ----------------

class ChatIn(BaseModel):
    message: str


class TaskIn(BaseModel):
    title: str
    priority: str = "medium"
    due_at: str | None = None
    estimate_minutes: int = 45
    status: str = "todo"


class GoalIn(BaseModel):
    title: str
    progress: int = 0
    why: str = ""
    deadline: str | None = None
    status: str = "active"
    milestones: list | None = None


class ProjectIn(BaseModel):
    name: str
    status: str = "active"
    notes: str = ""


class MemoryIn(BaseModel):
    content: str
    category: str = ""
    title: str = ""


class LearningIn(BaseModel):
    topic: str
    minutes: int = 45
    notes: str = ""


class ReminderIn(BaseModel):
    text: str
    remind_at: str


class PlanIn(BaseModel):
    date: str | None = None


class IcsIn(BaseModel):
    ics_text: str


class AutomationIn(BaseModel):
    name: str
    kind: str
    schedule: str = "08:00"
    days: list[int] | None = None
    enabled: bool = True


class PrefsIn(BaseModel):
    display_name: str | None = None
    work_start: str | None = None
    work_end: str | None = None
    lunch_minutes: int | None = None


class ImportIn(BaseModel):
    data: dict
    confirm: bool = False


# ---------------- helpers ----------------

def _streak(days: list[str]) -> int:
    day_set = set(days)
    streak, cursor = 0, date.today()
    if cursor.isoformat() not in day_set:
        cursor = cursor.fromordinal(cursor.toordinal() - 1)
    while cursor.isoformat() in day_set:
        streak += 1
        cursor = cursor.fromordinal(cursor.toordinal() - 1)
    return streak


def _upcoming_events(days: int = 7) -> list[dict]:
    start = date.today().isoformat()
    end = (date.today() + timedelta(days=days)).isoformat()
    evs = [e for e in store.all("calendar")
           if start <= str(e.get("starts_at", ""))[:10] <= end]
    return sorted(evs, key=lambda e: str(e.get("starts_at", "")))


def _import_calendar(text: str) -> dict:
    events = parse_ics(text)
    existing_uids = {str(e.get("uid")) for e in store.all("calendar")}
    added = 0
    for ev in events:
        if ev["uid"] in existing_uids:
            continue
        store.put("calendar", {"id": new_id(), **ev})
        existing_uids.add(ev["uid"])
        added += 1
    store.log("calendar_import", {"parsed": len(events)}, {"added": added})
    return {"parsed": len(events), "added": added, "skipped": len(events) - added}


# ---------------- API ----------------

@app.get("/api/health")
def health():
    try:
        store.all("tasks")
        store_ok = True
    except Exception:
        store_ok = False
    return {
        "ok": True,
        "store": store.name,
        "store_ok": store_ok,
        "model": llm.status(),
        "notifications": notify.status(),
        "auth_required": bool(config.FOUNDER_API_KEY),
        "worker_enabled": config.WORKER_ENABLED,
        "date": date.today().isoformat(),
    }


@app.get("/api/state")
def state():
    s = agent.state_summary()
    learning_streak = _streak([str(l.get("created_at", ""))[:10] for l in store.all("learning")])
    done_today = len(s["tasks"]["done_today"])
    total_today = done_today + len([t for t in s["tasks"]["pending"]
                                    if str(t.get("due_at") or "")[:10] == date.today().isoformat()])
    focus = round(100 * done_today / total_today) if total_today else (100 if done_today else 0)
    return {
        "tasks": store.all("tasks"),
        "goals": s["goals"],
        "projects": s["projects"],
        "memories": store.all("memories"),
        "learning": store.all("learning"),
        "reminders": store.all("reminders"),
        "calendar_events": _upcoming_events(7),
        "automations": store.all("automations"),
        "today_plan": s["today_plan"],
        "overdue": s["tasks"]["overdue"],
        "pending_count": len(s["tasks"]["pending"]),
        "done_today": done_today,
        "learning_minutes_week": s["learning_minutes_week"],
        "learning_streak_days": learning_streak,
        "focus_score": focus,
        "weekly_insights": agent.build_weekly_review(s)["insights"],
        "profile": agent.profile(),
        "store": store.name,
        "model": llm.status(),
        "notifications": notify.status(),
        "auth_required": bool(config.FOUNDER_API_KEY),
    }


@app.post("/api/chat")
def chat(body: ChatIn, request: Request):
    if _rate_limited(request.client.host if request.client else "unknown"):
        raise HTTPException(429, "rate limit exceeded — slow down a little")
    if not body.message.strip():
        raise HTTPException(400, "message is empty")
    return agent.handle(body.message)


# ---- tasks ----

@app.post("/api/tasks")
def create_task(body: TaskIn):
    _, result = agent.tool_create_task(body.title, body.priority, body.due_at, body.estimate_minutes)
    store.log("create_task", body.model_dump(), {"ok": True})
    return result["task"]


@app.patch("/api/tasks/{task_id}")
def update_task(task_id: str, body: TaskIn | None = None, status: str | None = None):
    task = store.get("tasks", task_id)
    if not task:
        raise HTTPException(404, "task not found")
    if status:
        task["status"] = status
    if body:
        for k, v in body.model_dump().items():
            task[k] = v
    if task.get("status") == "done" and not task.get("completed_at"):
        task["completed_at"] = datetime.now().isoformat()
    return store.put("tasks", task)


@app.post("/api/tasks/{task_id}/complete")
def complete_task(task_id: str):
    return update_task(task_id, status="done")


@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: str):
    return {"deleted": store.delete("tasks", task_id)}


# ---- goals / projects ----

@app.post("/api/goals")
def create_goal(body: GoalIn):
    _, result = agent.tool_create_goal(body.title, body.progress, body.why, body.deadline)
    goal = result["goal"]
    if body.milestones:
        goal["milestones"] = body.milestones
        store.put("goals", goal)
    return goal


@app.patch("/api/goals/{goal_id}")
def update_goal(goal_id: str, body: GoalIn):
    goal = store.get("goals", goal_id)
    if not goal:
        raise HTTPException(404, "goal not found")
    goal.update(body.model_dump(exclude_none=False))
    return store.put("goals", goal)


@app.post("/api/projects")
def create_project(body: ProjectIn):
    _, result = agent.tool_create_project(body.name, body.status)
    return result["project"]


# ---- memory ----

@app.post("/api/memory")
def remember(body: MemoryIn):
    _, result = agent.tool_remember(body.content, body.category, body.title)
    return store.get("memories", result["memory_id"]) or result


@app.get("/api/memory/search")
def search_memory(q: str):
    _, result = agent.tool_search_memory(q)
    return {"hits": result.get("hits", [])}


@app.delete("/api/memory/{memory_id}")
def delete_memory(memory_id: str):
    return {"deleted": store.delete("memories", memory_id)}


# ---- learning / reminders ----

@app.post("/api/learning")
def log_learning(body: LearningIn):
    _, result = agent.tool_record_learning(body.topic, body.minutes)
    return result["log"]


@app.post("/api/reminders")
def create_reminder(body: ReminderIn):
    _, result = agent.tool_create_reminder(body.text, body.remind_at)
    return result["reminder"]


# ---- plan / reports ----

@app.post("/api/plan/generate")
def generate_plan(body: PlanIn | None = None):
    when = None
    if body and body.date:
        try:
            when = date.fromisoformat(body.date)
        except ValueError:
            raise HTTPException(400, "date must be YYYY-MM-DD")
    _, result = agent.tool_plan_day(when)
    return result["plan"]


@app.get("/api/report/weekly")
def weekly_report():
    _, result = agent.tool_weekly_review()
    return result["review"]


# ---- calendar ----

@app.get("/api/calendar")
def list_calendar(days: int = 7):
    return {"events": _upcoming_events(days)}


@app.post("/api/calendar/import-ics")
def import_ics(body: IcsIn):
    if not body.ics_text.strip():
        raise HTTPException(400, "ics_text is empty")
    return _import_calendar(body.ics_text)


@app.post("/api/calendar/sync")
def sync_calendar():
    """Fetch the owner-configured ICS feed (CALENDAR_ICS_URL) server-side."""
    if not config.CALENDAR_ICS_URL:
        raise HTTPException(400, "CALENDAR_ICS_URL is not configured in .env")
    import httpx

    try:
        r = httpx.get(config.CALENDAR_ICS_URL, timeout=30.0, follow_redirects=True)
        r.raise_for_status()
    except Exception as e:
        raise HTTPException(502, f"could not fetch calendar feed: {e}")
    return _import_calendar(r.text)


@app.delete("/api/calendar/{event_id}")
def delete_event(event_id: str):
    return {"deleted": store.delete("calendar", event_id)}


# ---- automations ----

@app.get("/api/automations")
def list_automations():
    worker.ensure_defaults()
    return {"automations": store.all("automations")}


@app.post("/api/automations")
def create_automation(body: AutomationIn):
    rec = {"id": new_id(), **body.model_dump()}
    return store.put("automations", rec)


@app.patch("/api/automations/{rule_id}")
def update_automation(rule_id: str, body: AutomationIn):
    rec = store.get("automations", rule_id)
    if not rec:
        raise HTTPException(404, "automation not found")
    rec.update(body.model_dump())
    return store.put("automations", rec)


@app.post("/api/automations/{rule_id}/run")
def run_automation_now(rule_id: str):
    rec = store.get("automations", rule_id)
    if not rec:
        raise HTTPException(404, "automation not found")
    summary, kind = worker.run_automation(rec)
    rec["last_run_at"] = datetime.now().isoformat()
    rec["last_run_date"] = date.today().isoformat()
    store.put("automations", rec)
    return {"kind": kind, "summary": summary}


# ---- settings / notifications ----

@app.get("/api/settings")
def get_settings():
    return {
        "profile": agent.profile(),
        "model": llm.status(),
        "notifications": notify.status(),
        "store": store.name,
        "auth_required": bool(config.FOUNDER_API_KEY),
        "calendar_feed_configured": bool(config.CALENDAR_ICS_URL),
        "timezone": config.FOUNDER_TZ,
    }


@app.patch("/api/settings")
def update_settings(body: PrefsIn):
    profile = agent.profile()
    prefs = dict(profile.get("preferences") or {})
    if body.display_name:
        profile["display_name"] = body.display_name
    if body.work_start:
        prefs["work_start"] = body.work_start
    if body.work_end:
        prefs["work_end"] = body.work_end
    if body.lunch_minutes is not None:
        prefs["lunch_minutes"] = body.lunch_minutes
    profile["preferences"] = prefs
    return store.put("profile", profile)


@app.post("/api/notify/test")
def notify_test():
    result = notify.send("Founder OS", "Test notification — your channels work. 🚀".replace(" 🚀", ""))
    return {"configured": notify.status(), **result}


# ---- worker ----

@app.post("/api/worker/tick")
def worker_tick():
    return worker.tick()


def _worker_loop() -> None:
    log.info("background worker started (every %ss)", config.WORKER_INTERVAL_SEC)
    while True:
        try:
            result = worker.tick()
            if result["notifications"]:
                log.info("worker: %s notification(s)", len(result["notifications"]))
        except Exception:  # noqa: BLE001 - worker must never die silently-looping
            log.exception("worker tick failed")
        time.sleep(max(config.WORKER_INTERVAL_SEC, 5))


# ---- backup / export / import ----

EXPORT_COLLECTIONS = ["profile", "memories", "projects", "goals", "tasks",
                      "plans", "learning", "reminders", "calendar", "automations"]


@app.get("/api/export")
def export_data():
    return {
        "app": "founder-os",
        "version": 1,
        "exported_at": datetime.now().isoformat(),
        "collections": {c: store.all(c) for c in EXPORT_COLLECTIONS},
        "memory_chunks": store.export_chunks(),
    }


@app.post("/api/import")
def import_data(body: ImportIn):
    if not body.confirm:
        raise HTTPException(400, "send {\"confirm\": true, \"data\": {...}} to apply import")
    data = body.data
    if data.get("app") != "founder-os":
        raise HTTPException(400, "not a Founder OS export")
    counts = {}
    for coll, records in (data.get("collections") or {}).items():
        if coll not in TABLES:
            continue
        n = 0
        for rec in records or []:
            if isinstance(rec, dict) and rec.get("id"):
                store.put(coll, rec)
                n += 1
        counts[coll] = n
    chunks = data.get("memory_chunks") or []
    by_memory: dict[str, list[dict]] = {}
    for ch in chunks:
        by_memory.setdefault(str(ch.get("memory_id")), []).append(ch)
    for mid, mchunks in by_memory.items():
        store.replace_chunks(mid, mchunks)
    store.log("import", {"collections": counts}, {"chunks": len(chunks)})
    return {"imported": counts, "chunks": len(chunks)}


@app.get("/api/backup")
def backup_db():
    if not isinstance(store, LocalStore):
        raise HTTPException(409, "Supabase store: use GET /api/export instead of a file backup")
    path = Path(config.DB_PATH)
    if not path.exists():
        raise HTTPException(404, "database file not found yet")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return FileResponse(path, filename=f"founder-os-backup-{stamp}.db",
                        media_type="application/octet-stream")


# ---- demo seed ----

@app.post("/api/seed")
def seed_demo():
    if store.all("tasks"):
        return {"seeded": False, "reason": "tasks already exist"}
    agent.ensure_profile()
    tomorrow = date.fromordinal(date.today().toordinal() + 1).isoformat()
    agent.tool_create_project("GenSolutions — BFO billing module", "active")
    agent.tool_create_project("AI Form Filler", "active")
    agent.tool_create_goal("Finish the BFO billing module", 40, "Client launch depends on it", tomorrow)
    agent.tool_create_goal("Master LangGraph agents", 25, "Core skill for the next product")
    agent.tool_create_task("Build BFO invoice API endpoint", "high", tomorrow, 90, "BFO")
    agent.tool_create_task("Read the BGE-M3 paper (hybrid search section)", "medium", tomorrow, 60)
    agent.tool_create_task("Prepare client demo script", "high", None, 120, "GenSolutions")
    agent.tool_create_task("Review yesterday's learning notes", "low", None, 25)
    agent.tool_remember("Decided to pause feature X on BFO because users asked for billing first.",
                        "business", "BFO billing-first decision")
    agent.tool_remember("Prefer deep-work blocks in the morning; meetings after lunch.",
                        "preference", "Work rhythm preference")
    agent.tool_remember("Learning LangGraph: agent state graphs and tool nodes.",
                        "learning", "LangGraph study")
    agent.tool_record_learning("LangGraph state graphs", 45)
    agent.tool_plan_day()
    return {"seeded": True}


# ---------------- frontend ----------------

@app.get("/")
def index():
    return FileResponse(config.FRONTEND_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(config.FRONTEND_DIR)), name="static")


if __name__ == "__main__":
    import uvicorn

    if config.WORKER_ENABLED:
        threading.Thread(target=_worker_loop, daemon=True, name="fos-worker").start()
    print(f"Founder OS on http://{config.HOST}:{config.PORT}  (store={store.name}, model={llm.status()}, "
          f"auth={'on' if config.FOUNDER_API_KEY else 'off'}, worker={'on' if config.WORKER_ENABLED else 'off'})")
    uvicorn.run(app, host=config.HOST, port=config.PORT)
