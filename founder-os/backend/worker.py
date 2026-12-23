"""Proactive worker: reminders, follow-ups, automations.

Runs three ways:
- background thread when the server starts (WORKER_ENABLED=1, default)
- POST /api/worker/tick (manual / cron / external scheduler)
- the frontend polls it periodically as a safety net

Follow-ups are throttled (overdue: 1/day per task, stalled goals: 1/2 days)
so the assistant nudges instead of spamming. Notifications go to every
configured channel (Telegram/webhook) and are always returned in the tick
result for in-app display.
"""
import logging
from datetime import date, datetime, timedelta

import notify
from store import new_id

log = logging.getLogger("founder_os.worker")

DEFAULT_AUTOMATIONS = [
    {"name": "Morning daily plan", "kind": "daily_plan", "schedule": "08:00", "days": [0, 1, 2, 3, 4, 5, 6]},
    {"name": "Overdue scan", "kind": "overdue_scan", "schedule": "09:00", "days": [0, 1, 2, 3, 4, 5, 6]},
    {"name": "Weekly review", "kind": "weekly_review", "schedule": "17:00", "days": [4]},
]


class Worker:
    def __init__(self, store, agent):
        self.store = store
        self.agent = agent

    # -- automations ---------------------------------------------------------
    def ensure_defaults(self) -> None:
        if self.store.all("automations"):
            return
        for a in DEFAULT_AUTOMATIONS:
            self.store.put("automations", {
                "id": new_id(), "name": a["name"], "kind": a["kind"],
                "schedule": a["schedule"], "days": a["days"], "enabled": True,
            })
        log.info("seeded default automations")

    def run_automation(self, rule: dict) -> tuple[str, str]:
        """Returns (summary_for_notification, kind)."""
        kind = rule.get("kind", "")
        if kind == "daily_plan":
            reply, _ = self.agent.tool_plan_day()
            return reply.split("\n")[0] + "\nYour day is planned — open Founder OS to see the blocks.", kind
        if kind == "overdue_scan":
            s = self.agent.state_summary()
            n = len(s["tasks"]["overdue"])
            if n:
                titles = "; ".join(t["title"] for t in s["tasks"]["overdue"])
                return f"{n} overdue task(s): {titles}", kind
            return "Overdue scan: nothing overdue. Clean.", kind
        if kind == "weekly_review":
            reply, _ = self.agent.tool_weekly_review()
            return reply, kind
        return f"Automation {rule.get('name', kind)} ran.", kind

    def _due_rules(self, now: datetime) -> list[dict]:
        today = now.date().isoformat()
        hhmm = now.strftime("%H:%M")
        due = []
        for rule in self.store.all("automations"):
            if not rule.get("enabled", True):
                continue
            days = rule.get("days") or [0, 1, 2, 3, 4, 5, 6]
            if now.weekday() not in days:
                continue
            if hhmm < str(rule.get("schedule", "08:00")):
                continue
            if str(rule.get("last_run_date", ""))[:10] == today:
                continue
            due.append(rule)
        return due

    # -- main tick -------------------------------------------------------------
    def tick(self, now: datetime | None = None) -> dict:
        now = now or datetime.now()
        today = now.date().isoformat()
        notifications: list[str] = []
        reminders_sent = 0

        def push(title: str, body: str) -> None:
            notifications.append(f"{title}: {body}" if body and body != title else title)
            notify.send(title, body)

        # reminders
        for r in self.store.all("reminders"):
            if r.get("status") == "pending" and str(r.get("remind_at", "")) <= now.isoformat():
                r["status"] = "sent"
                self.store.put("reminders", r)
                push("Reminder", str(r.get("text", "")))
                reminders_sent += 1

        # overdue follow-ups (1/day per task)
        for t in self.agent.state_summary()["tasks"]["overdue"]:
            if str(t.get("last_followup_at", ""))[:10] == today:
                continue
            t["last_followup_at"] = today
            self.store.put("tasks", t)
            push("Overdue follow-up",
                 f"\"{t['title']}\" was due {t.get('due_at')}. Re-plan it or drop it explicitly.")

        # stalled goals (1 per 2 days, after 4 silent days)
        for g in self.store.all("goals"):
            if int(g.get("progress", 0)) >= 100:
                continue
            try:
                updated = date.fromisoformat(str(g.get("updated_at", today))[:10])
                last_fu = str(g.get("last_followup_at", ""))[:10]
                last_fu_d = date.fromisoformat(last_fu) if last_fu else None
            except ValueError:
                continue
            stale_days = (now.date() - updated).days
            if stale_days >= 4 and not (last_fu_d and (now.date() - last_fu_d).days < 2):
                g["last_followup_at"] = today
                self.store.put("goals", g)
                push("Goal check-in",
                     f"\"{g['title']}\" ({g.get('progress', 0)}%) has had no update in {stale_days} days. What's the blocker?")

        # automations
        ran: list[str] = []
        for rule in self._due_rules(now):
            try:
                summary, kind = self.run_automation(rule)
                rule["last_run_date"] = today
                rule["last_run_at"] = now.isoformat()
                self.store.put("automations", rule)
                self.store.log(f"automation:{kind}", {"rule": rule.get("name")}, {"ok": True})
                ran.append(rule.get("name", kind))
                push(str(rule.get("name", "Automation")), summary)
            except Exception as e:  # noqa: BLE001 - one bad rule must not kill the tick
                log.exception("automation %s failed: %s", rule.get("name"), e)
                self.store.log(f"automation:{rule.get('kind')}", {"rule": rule.get("name")}, {"ok": False, "error": str(e)})

        return {
            "notifications": notifications,
            "reminders_sent": reminders_sent,
            "automations_run": ran,
            "checked_at": now.isoformat(),
        }
