"""Deterministic daily scheduler.

The LLM interprets and explains; this code calculates. Time maths, deadline
ordering, calendar busy-block avoidance, pomodoro splitting and overflow
reporting are pure functions here so they are correct by construction and
unit-testable without any model.

busy: [{"title":..., "start":"HH:MM", "end":"HH:MM"}] for the planned date —
tasks are never placed over a busy block; the block itself is shown in the plan.
"""
from datetime import date

PRIORITY_WEIGHT = {"high": 0, "urgent": 0, "medium": 1, "normal": 1, "low": 2}
POMODORO = 50        # focus chunk for long tasks
POMO_BREAK = 10      # break between chunks of the same task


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
    busy: list[dict] | None = None,
) -> dict:
    prefs = prefs or {}
    start = _mins(str(prefs.get("work_start", "09:00")), 9 * 60)
    end = _mins(str(prefs.get("work_end", "21:00")), 21 * 60)
    lunch_at, lunch_len = 13 * 60, int(prefs.get("lunch_minutes", 45))
    day_len = max(end - start, 0)

    busy_blocks = []
    for b in busy or []:
        bs, be = _mins(str(b.get("start", "")), -1), _mins(str(b.get("end", "")), -1)
        if bs >= 0 and be > bs:
            busy_blocks.append((bs, be, str(b.get("title", "Calendar event"))))
    busy_blocks.sort()

    pending = [t for t in tasks if str(t.get("status", "todo")) != "done"]
    ordered = sort_tasks(pending, plan_date)

    blocks: list[dict] = []
    overflow: list[str] = []
    cursor = start
    lunch_done = False
    since_break = 0

    def skip_busy() -> None:
        nonlocal cursor
        moved = True
        while moved:
            moved = False
            for bs, be, _ in busy_blocks:
                if bs <= cursor < be:
                    cursor = be
                    moved = True

    def maybe_lunch(before_place: bool, length: int = 0) -> None:
        nonlocal cursor, lunch_done
        if lunch_done or cursor + lunch_len > end:
            return
        # Before a block that would straddle 13:00 (and we are near lunch), or
        # right after crossing 13:00 — whichever comes first.
        if before_place:
            if cursor >= lunch_at - 60 and cursor < lunch_at <= cursor + length:
                blocks.append({"title": "Lunch", "kind": "break", "start": _fmt(cursor),
                               "end": _fmt(cursor + lunch_len), "task_id": ""})
                cursor += lunch_len
                lunch_done = True
        elif cursor >= lunch_at:
            blocks.append({"title": "Lunch", "kind": "break", "start": _fmt(cursor),
                           "end": _fmt(cursor + lunch_len), "task_id": ""})
            cursor += lunch_len
            lunch_done = True

    def place(title: str, kind: str, length: int, ref_id: str = "") -> bool:
        nonlocal cursor, since_break
        # Find a slot that does not overlap any busy block: a block must not
        # start inside a busy block NOR straddle its start. Pushing the whole
        # block after the conflict keeps blocks intact and deterministic.
        for _ in range(12):
            skip_busy()
            maybe_lunch(True, length)
            skip_busy()
            conflict_end = next((be for bs, be, _ in busy_blocks
                                 if cursor < be and cursor + length > bs), None)
            if conflict_end is None:
                break
            cursor = conflict_end
        if cursor + length > end:
            return False
        blocks.append({"title": title, "kind": kind, "start": _fmt(cursor),
                       "end": _fmt(cursor + length), "task_id": ref_id})
        cursor += length
        maybe_lunch(False)
        since_break += 1
        if since_break >= 3 and cursor + 15 <= end:
            blocks.append({"title": "Break", "kind": "break", "start": _fmt(cursor),
                           "end": _fmt(cursor + 15), "task_id": ""})
            cursor += 15
            since_break = 0
        return True

    for t in ordered:
        total = max(15, min(int(t.get("estimate_minutes") or 45), 480))
        title = str(t.get("title", "Task"))
        ref = str(t.get("id", ""))
        placed = 0
        remaining = total
        first = True
        while remaining > 0:
            chunk = min(remaining, POMODORO) if total > 60 else remaining
            if not place(title, "task", chunk, ref):
                break
            placed += chunk
            remaining -= chunk
            first = False
            if remaining > 0:
                skip_busy()
                if cursor + POMO_BREAK <= end:
                    blocks.append({"title": "Break", "kind": "break", "start": _fmt(cursor),
                                   "end": _fmt(cursor + POMO_BREAK), "task_id": ""})
                    cursor += POMO_BREAK
        if placed == 0:
            overflow.append(title)
        elif remaining > 0:
            overflow.append(f"{title} (only {placed} of {total} min fits today)")

    if not learning_done:
        if not place(str(prefs.get("learning_block_title", "Learning session")), "learning", 60):
            overflow.append("Learning session (no time left today)")

    if cursor + 30 <= end:
        place("Day review — update task & goal progress", "review", 30)

    for bs, be, title in busy_blocks:
        if start <= bs < end:
            blocks.append({"title": title, "kind": "busy", "start": _fmt(bs),
                           "end": _fmt(min(be, end)), "task_id": ""})
    blocks.sort(key=lambda b: b["start"])

    used = sum(
        (int(b["end"][:2]) * 60 + int(b["end"][3:])) - (int(b["start"][:2]) * 60 + int(b["start"][3:]))
        for b in blocks if b["kind"] not in ("break", "busy")
    )
    return {
        "date": plan_date.isoformat(),
        "blocks": blocks,
        "overflow": overflow,
        "work_window": f"{_fmt(start)}-{_fmt(end)}",
        "utilisation_pct": round(100 * used / day_len) if day_len else 0,
        "tasks_considered": len(ordered),
    }
