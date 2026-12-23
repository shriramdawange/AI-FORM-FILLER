"""Deterministic daily scheduler.

The LLM interprets and explains; this code calculates. Time maths, deadline
ordering and overflow reporting are pure functions here so they are correct
by construction and unit-testable without any model.
"""
from datetime import date

PRIORITY_WEIGHT = {"high": 0, "urgent": 0, "medium": 1, "normal": 1, "low": 2}


def _mins(hhmm: str, fallback: int) -> int:
    try:
        h, m = hhmm.split(":")
        return int(h) * 60 + int(m)
    except Exception:
        return fallback


def _fmt(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def sort_tasks(tasks: list[dict], today: date) -> list[dict]:
    """Overdue first, then earliest due, then priority, then oldest."""

    def key(t: dict):
        due = str(t.get("due_at") or "")
        try:
            due_d = date.fromisoformat(due[:10]) if due else None
        except ValueError:
            due_d = None
        overdue = 0 if (due_d and due_d < today) else 1
        return (
            overdue,
            due_d.isoformat() if due_d else "9999-12-31",
            PRIORITY_WEIGHT.get(str(t.get("priority", "medium")).lower(), 1),
            str(t.get("created_at") or ""),
        )

    return sorted(tasks, key=key)


def build_plan(
    tasks: list[dict],
    plan_date: date,
    prefs: dict | None = None,
    learning_done: bool = False,
) -> dict:
    prefs = prefs or {}
    start = _mins(str(prefs.get("work_start", "09:00")), 9 * 60)
    end = _mins(str(prefs.get("work_end", "21:00")), 21 * 60)
    lunch_at, lunch_len = 13 * 60, int(prefs.get("lunch_minutes", 45))
    day_len = max(end - start, 0)

    pending = [t for t in tasks if str(t.get("status", "todo")) != "done"]
    ordered = sort_tasks(pending, plan_date)

    blocks: list[dict] = []
    overflow: list[str] = []
    cursor = start
    lunch_done = False
    since_break = 0

    def place(title: str, kind: str, length: int, ref_id: str = "") -> bool:
        nonlocal cursor, lunch_done, since_break
        if not lunch_done and cursor >= lunch_at - 60 and cursor < lunch_at <= cursor + length and cursor + length <= end:
            blocks.append({"title": "Lunch", "kind": "break", "start": _fmt(cursor),
                           "end": _fmt(cursor + lunch_len), "task_id": ""})
            cursor += lunch_len
            lunch_done = True
        if cursor + length > end:
            return False
        blocks.append({"title": title, "kind": kind, "start": _fmt(cursor),
                       "end": _fmt(cursor + length), "task_id": ref_id})
        cursor += length
        if not lunch_done and cursor >= lunch_at and cursor + lunch_len <= end:
            blocks.append({"title": "Lunch", "kind": "break", "start": _fmt(cursor),
                           "end": _fmt(cursor + lunch_len), "task_id": ""})
            cursor += lunch_len
            lunch_done = True
        since_break += 1
        if since_break >= 3 and cursor + 15 <= end:
            blocks.append({"title": "Break", "kind": "break", "start": _fmt(cursor),
                           "end": _fmt(cursor + 15), "task_id": ""})
            cursor += 15
            since_break = 0
        return True

    for t in ordered:
        length = int(t.get("estimate_minutes") or 45)
        length = max(15, min(length, 240))
        if not place(str(t.get("title", "Task")), "task", length, str(t.get("id", ""))):
            overflow.append(str(t.get("title", "Task")))

    if not learning_done:
        if not place(str(prefs.get("learning_block_title", "Learning session")), "learning", 60):
            overflow.append("Learning session (no time left today)")

    if cursor + 30 <= end:
        place("Day review — update task & goal progress", "review", 30)

    used = sum(
        (int(b["end"][:2]) * 60 + int(b["end"][3:])) - (int(b["start"][:2]) * 60 + int(b["start"][3:]))
        for b in blocks if b["kind"] != "break"
    )
    return {
        "date": plan_date.isoformat(),
        "blocks": blocks,
        "overflow": overflow,
        "work_window": f"{_fmt(start)}-{_fmt(end)}",
        "utilisation_pct": round(100 * used / day_len) if day_len else 0,
        "tasks_considered": len(ordered),
    }
