"""Founder OS backend: FastAPI API + serves the web app.

Run:  python main.py   ->   http://localhost:8000   (binds 0.0.0.0 for LAN/mobile)
"""
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import config
from agent import Agent
from llm import Llm
from store import make_store, new_id

app = FastAPI(title="Founder OS")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

store = make_store()
llm = Llm()
agent = Agent(store, llm)
agent.ensure_profile()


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


# ---------------- API ----------------

@app.get("/api/health")
def health():
    return {
        "ok": True,
        "store": store.name,
        "model": llm.status(),
        "date": date.today().isoformat(),
    }


@app.get("/api/state")
def state():
    s = agent.state_summary()
    s["profile"] = agent.profile()
    weekly = agent.build_weekly_review(s)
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
        "today_plan": s["today_plan"],
        "overdue": s["tasks"]["overdue"],
        "pending_count": len(s["tasks"]["pending"]),
        "done_today": done_today,
        "learning_minutes_week": s["learning_minutes_week"],
        "learning_streak_days": learning_streak,
        "focus_score": focus,
        "weekly_insights": weekly["insights"],
        "profile": s["profile"],
        "store": store.name,
        "model": llm.status(),
    }


def _streak(days: list[str]) -> int:
    uniq = sorted(set(days), reverse=True)
    streak, cursor = 0, date.today()
    day_set = set(uniq)
    if cursor.isoformat() not in day_set:
        cursor = cursor.fromordinal(cursor.toordinal() - 1)
    while cursor.isoformat() in day_set:
        streak += 1
        cursor = cursor.fromordinal(cursor.toordinal() - 1)
    return streak


@app.post("/api/chat")
def chat(body: ChatIn):
    if not body.message.strip():
        raise HTTPException(400, "message is empty")
    return agent.handle(body.message)


@app.post("/api/tasks")
def create_task(body: TaskIn):
    _, result = agent.tool_create_task(body.title, body.priority, body.due_at,
                                       body.estimate_minutes)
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


@app.post("/api/memory")
def remember(body: MemoryIn):
    _, result = agent.tool_remember(body.content, body.category, body.title)
    mem = store.get("memories", result["memory_id"])
    return mem or result


@app.get("/api/memory/search")
def search_memory(q: str):
    _, result = agent.tool_search_memory(q)
    return {"hits": result.get("hits", [])}


@app.delete("/api/memory/{memory_id}")
def delete_memory(memory_id: str):
    return {"deleted": store.delete("memories", memory_id)}


@app.post("/api/learning")
def log_learning(body: LearningIn):
    _, result = agent.tool_record_learning(body.topic, body.minutes)
    return result["log"]


@app.post("/api/reminders")
def create_reminder(body: ReminderIn):
    _, result = agent.tool_create_reminder(body.text, body.remind_at)
    return result["reminder"]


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


@app.post("/api/worker/tick")
def worker_tick():
    return agent.worker_tick()


@app.post("/api/seed")
def seed_demo():
    """Demo data so the app is alive on first run. Idempotent: skips if tasks exist."""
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

    print(f"Founder OS on http://{config.HOST}:{config.PORT}  (store={store.name}, model={llm.status()})")
    uvicorn.run(app, host=config.HOST, port=config.PORT)
