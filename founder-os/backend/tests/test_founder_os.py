"""Offline tests: no Ollama, no Supabase needed (rules agent + hash embeddings)."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["FOUNDER_DB_PATH"] = str(Path(tempfile.mkdtemp()) / "test.db")
os.environ.pop("SUPABASE_SECRET_KEY", None)

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402

client = TestClient(main.app)


def test_health_and_seed():
    h = client.get("/api/health").json()
    assert h["ok"] and h["store"] == "local-sqlite"
    assert client.post("/api/seed").json()["seeded"] is True
    assert client.post("/api/seed").json()["seeded"] is False  # idempotent


def test_state_shape():
    s = client.get("/api/state").json()
    assert s["pending_count"] >= 3
    assert len(s["goals"]) == 2 and s["goals"][0]["progress"] == 40
    assert s["learning_minutes_week"] == 45
    assert s["today_plan"]


def test_chat_task_lifecycle():
    r = client.post("/api/chat", json={
        "message": "Add task: Write launch notes, high priority, due tomorrow"}).json()
    assert "Task added" in r["reply"] and r["actions"][0]["tool"] == "create_task"
    r = client.post("/api/chat", json={"message": "Complete the launch notes task"}).json()
    assert "marked complete" in r["reply"]


def test_chat_learning_and_memory():
    r = client.post("/api/chat", json={
        "message": "I studied pgvector hybrid search for 30 minutes"}).json()
    assert "Learning logged" in r["reply"] and "30 minutes" in r["reply"]
    r = client.post("/api/chat", json={
        "message": "Remember: I decided to ship billing before reports because clients asked for invoices"}).json()
    assert "Stored in memory" in r["reply"]
    r = client.post("/api/chat", json={"message": "What did I decide about billing?"}).json()
    assert "billing" in r["reply"].lower()


def test_chat_goal_update_and_plan():
    r = client.post("/api/chat", json={
        "message": "Create goal: Launch GenSolutions v2, currently 20%"}).json()
    assert "Goal created" in r["reply"]
    r = client.post("/api/chat", json={"message": "Plan my day"}).json()
    assert "Plan for" in r["reply"] and "09:00" in r["reply"]
    plan = client.get("/api/state").json()["today_plan"]
    data = plan.get("data") or plan
    assert data["blocks"] and all("start" in b and "end" in b for b in data["blocks"])


def test_weekly_and_worker():
    r = client.get("/api/report/weekly").json()
    assert "insights" in r
    w = client.post("/api/worker/tick").json()
    assert "notifications" in w and "checked_at" in w


def test_crud_endpoints():
    t = client.post("/api/tasks", json={"title": "Via API", "priority": "low"}).json()
    assert t["title"] == "Via API"
    done = client.post(f"/api/tasks/{t['id']}/complete").json()
    assert done["status"] == "done"
    g = client.post("/api/goals", json={"title": "API goal", "progress": 10}).json()
    patched = client.patch(f"/api/goals/{g['id']}", json={"title": "API goal", "progress": 55}).json()
    assert patched["progress"] == 55
