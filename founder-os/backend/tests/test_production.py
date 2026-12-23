"""Production tests: ICS parsing, scheduler busy-blocks/pomodoros, auth,
rate limiting, notifications, export/import round-trip, automations.
Offline: no Ollama/Supabase network needed."""
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["FOUNDER_DB_PATH"] = str(Path(tempfile.mkdtemp()) / "test.db")
os.environ.pop("SUPABASE_SECRET_KEY", None)

from fastapi.testclient import TestClient  # noqa: E402

import config  # noqa: E402
import main  # noqa: E402
import notify  # noqa: E402
from calendar_ics import parse_ics  # noqa: E402
from scheduler import build_plan  # noqa: E402

client = TestClient(main.app)


def _task(title, mins=45, pri="medium", due=None, status="todo"):
    return {"id": title, "title": title, "status": status, "priority": pri,
            "due_at": due, "estimate_minutes": mins, "created_at": "2026-01-01T00:00:00"}


# ---------------- ICS ----------------

ICS = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:evt-1@test
DTSTART:20261224T090000Z
DTEND:20261224T100000Z
SUMMARY:Client call with BFO team
LOCATION:Pune office
END:VEVENT
BEGIN:VEVENT
UID:evt-2@test
DTSTART;TZID=Asia/Kolkata:20261224T140000
DTEND;TZID=Asia/Kolkata:20261224T150000
SUMMARY:Deep work\, no meetings
END:VEVENT
END:VCALENDAR"""


def test_ics_parse():
    events = parse_ics(ICS)
    assert len(events) == 2
    assert events[0]["title"] == "Client call with BFO team"
    # Zulu 09:00Z -> 14:30 IST
    assert events[0]["starts_at"].startswith("2026-12-24T14:30")
    assert events[1]["title"] == "Deep work, no meetings"
    assert events[1]["starts_at"].startswith("2026-12-24T14:00")


def test_calendar_import_and_plan_respects_busy():
    r = client.post("/api/calendar/import-ics", json={"ics_text": ICS}).json()
    assert r["added"] == 2
    r2 = client.post("/api/calendar/import-ics", json={"ics_text": ICS}).json()
    assert r2["added"] == 0 and r2["skipped"] == 2  # dedupe by UID
    events = client.get("/api/calendar?days=365").json()["events"]
    assert len(events) >= 2

    plan = client.post("/api/plan/generate", json={"date": "2026-12-24"}).json()
    blocks = plan.get("blocks") or plan.get("data", {}).get("blocks") or []
    busy = [b for b in blocks if b["kind"] == "busy"]
    assert busy, "calendar busy blocks must appear in the plan"
    # no task block may overlap a busy block
    def to_min(hhmm):
        h, m = hhmm.split(":")
        return int(h) * 60 + int(m)
    for b in blocks:
        if b["kind"] == "task":
            for bb in busy:
                overlap = to_min(b["start"]) < to_min(bb["end"]) and to_min(bb["start"]) < to_min(b["end"])
                assert not overlap, f"task {b} overlaps busy {bb}"


# ---------------- scheduler v2 ----------------

def test_scheduler_pomodoro_split_and_overflow():
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    tasks = [_task("Long research", 180, "high", tomorrow), _task("Tiny", 15, "low")]
    plan = build_plan(tasks, date.today(), {"work_start": "09:00", "work_end": "11:00"},
                      learning_done=True)
    long_blocks = [b for b in plan["blocks"] if b["title"] == "Long research"]
    assert long_blocks and all(b["end"] > b["start"] for b in long_blocks)
    assert any("Tiny" in o or "Long research" in o for o in plan["overflow"])


def test_scheduler_busy_skip():
    tasks = [_task("Focus", 60)]
    busy = [{"title": "Meeting", "start": "09:00", "end": "10:00"}]
    plan = build_plan(tasks, date.today(), {"work_start": "09:00", "work_end": "21:00"},
                      learning_done=True, busy=busy)
    task_blocks = [b for b in plan["blocks"] if b["kind"] == "task"]
    assert task_blocks and task_blocks[0]["start"] >= "10:00"


# ---------------- auth & rate limit ----------------

def test_api_key_auth(monkeypatch):
    monkeypatch.setattr(config, "FOUNDER_API_KEY", "test-secret-key")
    assert client.get("/api/health").status_code == 200  # health stays open
    assert client.get("/api/state").status_code == 401
    assert client.get("/api/state", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/api/state", headers={"X-API-Key": "test-secret-key"}).status_code == 200
    assert client.get("/api/state", headers={"Authorization": "Bearer test-secret-key"}).status_code == 200


def test_rate_limit(monkeypatch):
    monkeypatch.setattr(config, "RATE_LIMIT_PER_MIN", 2)
    main._chat_hits.clear()
    codes = [client.post("/api/chat", json={"message": "status"}).status_code for _ in range(3)]
    assert codes[0] == 200 and codes[1] == 200 and codes[2] == 429


# ---------------- notifications ----------------

def test_notify_webhook(monkeypatch):
    sent = {}

    def fake_post(url, json=None, timeout=None, headers=None):
        sent["url"] = url
        sent["json"] = json

        class R:
            def raise_for_status(self):
                pass
        return R()

    monkeypatch.setattr(config, "NOTIFY_WEBHOOK_URL", "https://hooks.example.com/x")
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "")
    monkeypatch.setattr(notify.httpx, "post", fake_post)
    result = notify.send("Title", "Body")
    assert result["sent"] == ["webhook"] and not result["errors"]
    assert sent["json"]["title"] == "Title" and sent["json"]["source"] == "founder-os"


def test_notify_no_channels(monkeypatch):
    monkeypatch.setattr(config, "NOTIFY_WEBHOOK_URL", "")
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "")
    assert notify.send("T", "B") == {"sent": [], "errors": []}


# ---------------- export / import ----------------

def test_export_import_roundtrip():
    client.post("/api/memory", json={"content": "Export test memory about rockets", "category": "personal"})
    exported = client.get("/api/export").json()
    assert exported["app"] == "founder-os" and exported["memory_chunks"]
    # import requires confirm
    assert client.post("/api/import", json={"data": exported}).status_code == 400
    r = client.post("/api/import", json={"data": exported, "confirm": True}).json()
    assert r["imported"]["memories"] >= 1
    hits = client.get("/api/memory/search", params={"q": "rockets"}).json()["hits"]
    assert hits


# ---------------- automations ----------------

def test_automations_defaults_and_run():
    autos = client.get("/api/automations").json()["automations"]
    assert len(autos) >= 3
    kinds = {a["kind"] for a in autos}
    assert {"daily_plan", "overdue_scan", "weekly_review"} <= kinds
    rule = next(a for a in autos if a["kind"] == "overdue_scan")
    r = client.post(f"/api/automations/{rule['id']}/run").json()
    assert r["kind"] == "overdue_scan" and "summary" in r
    # toggling off persists
    patched = client.patch(f"/api/automations/{rule['id']}", json={
        "name": rule["name"], "kind": rule["kind"], "schedule": rule["schedule"],
        "days": rule.get("days"), "enabled": False}).json()
    assert patched["enabled"] is False
    client.patch(f"/api/automations/{rule['id']}", json={
        "name": rule["name"], "kind": rule["kind"], "schedule": rule["schedule"],
        "days": rule.get("days"), "enabled": True})


def test_worker_tick_shape():
    r = client.post("/api/worker/tick").json()
    assert "notifications" in r and "checked_at" in r and "automations_run" in r


def test_settings_endpoints():
    s = client.get("/api/settings").json()
    assert "model" in s and "notifications" in s
    patched = client.patch("/api/settings", json={"work_start": "08:30", "work_end": "20:00"}).json()
    assert patched["preferences"]["work_start"] == "08:30"
    client.patch("/api/settings", json={"work_start": "09:00", "work_end": "21:00"})
    t = client.post("/api/notify/test").json()
    assert "configured" in t  # no channels configured in test env -> sent empty, no crash
