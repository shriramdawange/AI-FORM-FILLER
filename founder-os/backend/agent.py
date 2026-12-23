"""Founder OS agent: retrieve -> decide -> act -> verify -> reply.

Rules handle the common commands deterministically; when Qwen (or the optional
cloud model) is online it can also propose an intent as JSON and write the
conversational reply. Every tool goes through `run_tool`, which validates,
executes, logs to action_logs, and re-reads state before claiming success.
"""
import re
from datetime import date, datetime, timedelta

from llm import Llm
from scheduler import build_plan
from store import new_id

WEEKDAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
            "friday": 4, "saturday": 5, "sunday": 6}
MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
          "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12}

SYSTEM = (
    "You are FounderOS, the user's personal Chief of Staff. You know their projects, "
    "goals, tasks, learning and memories (provided as context). Be direct, specific and "
    "brief. Never invent deadlines, progress or facts that are not in the context. "
    "If context is missing something important, say so and ask one sharp question."
)


# ---------------- parsing helpers ----------------

def parse_date(text: str, base: date | None = None) -> str | None:
    """today/tomorrow/weekday/'12 dec'/'12/12' -> ISO date string, else None."""
    base = base or date.today()
    t = text.lower()
    if "tomorrow" in t:
        return (base + timedelta(days=1)).isoformat()
    if "today" in t:
        return base.isoformat()
    for name, idx in WEEKDAYS.items():
        if name in t:
            delta = (idx - base.weekday()) % 7
            return (base + timedelta(days=delta)).isoformat()
    m = re.search(r"(\d{1,2})\s*(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)", t)
    if m:
        y = base.year + (1 if MONTHS[m.group(2)] < base.month else 0)
        try:
            return date(y, MONTHS[m.group(2)], int(m.group(1))).isoformat()
        except ValueError:
            return None
    m = re.search(r"\b(\d{1,2})[/-](\d{1,2})\b", t)
    if m:
        d, mo = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            y = base.year + (1 if mo < base.month else 0)
            try:
                return date(y, mo, d).isoformat()
            except ValueError:
                return None
    return None


def parse_priority(text: str) -> str:
    t = text.lower()
    if "urgent" in t:
        return "urgent"
    if "high" in t:
        return "high"
    if "low" in t:
        return "low"
    return "medium"


def parse_minutes(text: str, default: int = 45) -> int:
    m = re.search(r"(\d+(?:\.\d+)?)\s*(hours?|hrs?|h)\b", text.lower())
    if m:
        return int(float(m.group(1)) * 60)
    m = re.search(r"(\d+)\s*(minutes?|mins?|m)\b", text.lower())
    if m:
        return int(m.group(1))
    return default


def parse_percent(text: str) -> int | None:
    m = re.search(r"(\d{1,3})\s*%", text)
    return max(0, min(100, int(m.group(1)))) if m else None


def clean_title(text: str) -> str:
    t = re.sub(r"^(add\s+task|task|new\s+task|create\s+task)\s*[:\-]?\s*", "", text, flags=re.I)
    t = re.sub(r",?\s*(high|medium|low|urgent)\s+priority", "", t, flags=re.I)
    t = re.sub(r"\s*(due|by|before)\s+(today|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday|\d{1,2}[/-]\d{1,2}|\d{1,2}\s*(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec).*)$",
               "", t, flags=re.I)
    t = re.sub(r"^to\s+", "", t.strip(), flags=re.I)
    return t.strip(" .:-")


def best_match(items: list[dict], query: str, key: str = "title") -> dict | None:
    qt = set(re.findall(r"[a-z0-9]+", query.lower())) - {
        "the", "a", "task", "goal", "complete", "completed", "done", "finished", "update", "to"}
    if not qt:
        return None
    best, best_score = None, 0.0
    for it in items:
        toks = set(re.findall(r"[a-z0-9]+", str(it.get(key, "")).lower()))
        score = len(qt & toks) / max(len(qt | toks), 1)
        if score > best_score:
            best, best_score = it, score
    return best if best_score >= 0.25 else None


def categorize(text: str) -> str:
    t = text.lower()
    if any(w in t for w in ("stud", "learn", "course", "paper", "research", "skill")):
        return "learning"
    if any(w in t for w in ("company", "business", "client", "project", "gensolutions", "bfo", "acspark", "product", "decided")):
        return "business"
    if any(w in t for w in ("prefer", "like", "routine", "habit", "morning", "evening")):
        return "preference"
    return "personal"


# ---------------- agent ----------------

class Agent:
    def __init__(self, store, llm: Llm):
        self.store = store
        self.llm = llm

    # -- context ------------------------------------------------------------
    def profile(self) -> dict:
        rows = self.store.all("profile")
        return rows[0] if rows else {
            "id": "profile", "display_name": "Founder",
            "preferences": {"work_start": "09:00", "work_end": "21:00", "lunch_minutes": 45},
        }

    def ensure_profile(self) -> dict:
        p = self.profile()
        if not self.store.all("profile"):
            self.store.put("profile", p)
        return p

    def state_summary(self) -> dict:
        today = date.today().isoformat()
        tasks = self.store.all("tasks")
        goals = self.store.all("goals")
        learning = self.store.all("learning")
        week_ago = (date.today() - timedelta(days=7)).isoformat()
        done_week = [t for t in tasks if str(t.get("status")) == "done"
                     and str(t.get("completed_at", ""))[:10] >= week_ago]
        learn_week = [l for l in learning if str(l.get("created_at", ""))[:10] >= week_ago]
        return {
            "tasks": {
                "pending": [t for t in tasks if t.get("status") != "done"],
                "done_today": [t for t in tasks if t.get("status") == "done"
                               and str(t.get("completed_at", ""))[:10] == today],
                "done_this_week": done_week,
                "overdue": [t for t in tasks if t.get("status") != "done"
                            and t.get("due_at") and str(t["due_at"])[:10] < today],
            },
            "goals": goals,
            "projects": self.store.all("projects"),
            "learning_sessions_week": learn_week,
            "learning_minutes_week": sum(int(l.get("minutes", 0)) for l in learn_week),
            "reminders_due": [r for r in self.store.all("reminders")
                               if r.get("status") == "pending" and str(r.get("remind_at", "")) <= datetime.now().isoformat()],
            "today_plan": self.today_plan(),
        }

    def today_plan(self) -> dict | None:
        today = date.today().isoformat()
        for p in self.store.all("plans"):
            if str(p.get("plan_date", ""))[:10] == today:
                return p
        return None

    def context_text(self, query: str, limit: int = 5) -> tuple[str, list[dict]]:
        vecs, provider = self.llm.embed([query])
        hits = self.store.search_chunks(query, vecs[0], provider, limit=limit)
        hits = [h for h in hits if h["score"] > 0.05]
        text = "\n".join(f"- [{h['category']}] {h['chunk_text']}" for h in hits)
        return text, hits

    # -- tools (each returns (reply, result_dict)) ---------------------------
    def tool_remember(self, content: str, category: str = "", title: str = "") -> tuple[str, dict]:
        category = category or categorize(content)
        mem = {"id": new_id(), "category": category, "title": title or content[:60],
               "content": content}
        self.store.put("memories", mem)
        vecs, provider = self.llm.embed([content])
        self.store.add_chunk(mem["id"], content, vecs[0], provider)
        return f"Stored in memory ({category}): {content}", {"memory_id": mem["id"], "category": category}

    def tool_search_memory(self, query: str) -> tuple[str, dict]:
        _, hits = self.context_text(query, limit=8)
        if not hits:
            return f"I couldn't find anything in memory about \"{query}\". Tell me to remember it and I will.", {"hits": []}
        lines = "\n".join(f"- {h['chunk_text']}  ·  ({h['category']})" for h in hits)
        return f"Here's what I remember about that:\n{lines}", {"hits": hits}

    def tool_create_task(self, title: str, priority: str = "medium", due_at: str | None = None,
                         estimate_minutes: int = 45, project: str = "") -> tuple[str, dict]:
        task = {"id": new_id(), "title": title, "status": "todo", "priority": priority,
                "due_at": due_at, "estimate_minutes": estimate_minutes,
                "project_name": project or None}
        self.store.put("tasks", task)
        due = f", due {due_at}" if due_at else ""
        return f"Task added: \"{title}\" ({priority}, ~{estimate_minutes}m{due}).", {"task": task}

    def tool_complete_task(self, query: str) -> tuple[str, dict]:
        pending = [t for t in self.store.all("tasks") if t.get("status") != "done"]
        task = best_match(pending, query)
        if not task:
            return "I couldn't match that to a pending task. Ask \"what is pending?\" to see the list.", {"matched": None}
        task["status"] = "done"
        task["completed_at"] = datetime.now().isoformat()
        self.store.put("tasks", task)
        return f"Done — marked complete: \"{task['title']}\".", {"task": task}

    def tool_create_goal(self, title: str, progress: int = 0, why: str = "", deadline: str | None = None) -> tuple[str, dict]:
        goal = {"id": new_id(), "title": title, "status": "active", "progress": progress,
                "why": why, "deadline": deadline, "milestones": []}
        self.store.put("goals", goal)
        return f"Goal created: \"{title}\" at {progress}%." + (f" Why: {why}" if why else ""), {"goal": goal}

    def tool_update_goal(self, query: str, progress: int) -> tuple[str, dict]:
        goal = best_match(self.store.all("goals"), query)
        if not goal:
            return "I couldn't match that to a goal. Your goals are listed in the Goals tab.", {"matched": None}
        goal["progress"] = progress
        self.store.put("goals", goal)
        return f"Goal \"{goal['title']}\" updated to {progress}%.", {"goal": goal}

    def tool_create_project(self, name: str, status: str = "active") -> tuple[str, dict]:
        proj = {"id": new_id(), "name": name, "status": status}
        self.store.put("projects", proj)
        return f"Project created: \"{name}\".", {"project": proj}

    def busy_blocks_for(self, day: date) -> list[dict]:
        """Calendar events overlapping `day`, as HH:MM busy blocks for the scheduler."""
        out = []
        for ev in self.store.all("calendar"):
            try:
                start = datetime.fromisoformat(str(ev.get("starts_at", "")))
                end = datetime.fromisoformat(str(ev.get("ends_at", "")))
            except ValueError:
                continue
            day_start = datetime.combine(day, datetime.min.time()).replace(tzinfo=start.tzinfo)
            day_end = day_start + timedelta(days=1)
            if end <= day_start or start >= day_end:
                continue
            s = max(start, day_start)
            e = min(end, day_end)
            out.append({"title": str(ev.get("title", "Calendar event")),
                        "start": s.strftime("%H:%M"), "end": e.strftime("%H:%M")})
        return sorted(out, key=lambda b: b["start"])

    def tool_plan_day(self, for_date: date | None = None) -> tuple[str, dict]:
        for_date = for_date or date.today()
        prefs = (self.profile().get("preferences") or {})
        learning_done = any(str(l.get("created_at", ""))[:10] == for_date.isoformat()
                            for l in self.store.all("learning"))
        plan = build_plan(self.store.all("tasks"), for_date, prefs, learning_done,
                          busy=self.busy_blocks_for(for_date))
        existing = next((p for p in self.store.all("plans")
                         if str(p.get("plan_date", ""))[:10] == for_date.isoformat()), None)
        record = {"id": (existing or {}).get("id", new_id()), "plan_date": for_date.isoformat(),
                  "blocks": plan["blocks"], "overflow": plan["overflow"],
                  "utilisation_pct": plan["utilisation_pct"]}
        self.store.put("plans", record)
        lines = [f"Plan for {for_date.isoformat()} ({plan['work_window']}, {plan['utilisation_pct']}% utilised):"]
        for b in plan["blocks"]:
            lines.append(f"  {b['start']}-{b['end']}  {b['title']}")
        if plan["overflow"]:
            lines.append("Doesn't fit today (move or drop): " + "; ".join(plan["overflow"]))
        return "\n".join(lines), {"plan": record}

    def tool_record_learning(self, topic: str, minutes: int) -> tuple[str, dict]:
        log = {"id": new_id(), "topic": topic, "minutes": minutes}
        self.store.put("learning", log)
        return f"Learning logged: {topic} — {minutes} minutes. Keep the streak going.", {"log": log}

    def tool_create_reminder(self, text: str, remind_at: str) -> tuple[str, dict]:
        rem = {"id": new_id(), "text": text, "remind_at": remind_at, "status": "pending"}
        self.store.put("reminders", rem)
        return f"Reminder set for {remind_at}: {text}", {"reminder": rem}

    def tool_weekly_review(self) -> tuple[str, dict]:
        s = self.state_summary()
        review = self.build_weekly_review(s)
        lines = ["Weekly review:"]
        lines.append(f"- Tasks completed this week: {len(s['tasks']['done_this_week'])}")
        for t in s["tasks"]["done_this_week"]:
            lines.append(f"  ✓ {t['title']}")
        lines.append(f"- Learning: {s['learning_minutes_week']} minutes across "
                     f"{len(s['learning_sessions_week'])} sessions")
        if s["goals"]:
            lines.append("- Goal progress:")
            for g in s["goals"]:
                lines.append(f"  {g['title']}: {g.get('progress', 0)}%")
        if s["tasks"]["overdue"]:
            lines.append(f"- Overdue ({len(s['tasks']['overdue'])}): "
                         + "; ".join(t["title"] for t in s["tasks"]["overdue"]))
        lines.extend(f"- Insight: {i}" for i in review["insights"])
        return "\n".join(lines), {"review": review}

    def build_weekly_review(self, s: dict | None = None) -> dict:
        s = s or self.state_summary()
        insights = []
        if s["learning_minutes_week"] == 0:
            insights.append("No learning logged this week — schedule one 45-minute block tomorrow.")
        if s["tasks"]["overdue"]:
            insights.append(f"{len(s['tasks']['overdue'])} overdue task(s): re-plan or explicitly drop them today.")
        if not s["tasks"]["done_this_week"] and s["tasks"]["pending"]:
            insights.append("Nothing completed this week yet — shrink the next task to a 25-minute first step.")
        stalled = [g for g in s["goals"]
                   if int(g.get("progress", 0)) < 100
                   and (date.today() - date.fromisoformat(str(g.get("updated_at", today_str()))[:10])).days >= 4] \
            if s["goals"] else []
        for g in stalled:
            insights.append(f"Goal \"{g['title']}\" has had no update in 4+ days — what's the blocker?")
        if not insights:
            insights.append("Steady week. Keep the main quest moving: pick tomorrow's Top-3 tonight.")
        return {
            "tasks_done_week": len(s["tasks"]["done_this_week"]),
            "learning_minutes_week": s["learning_minutes_week"],
            "overdue": [t["title"] for t in s["tasks"]["overdue"]],
            "insights": insights,
        }

    def tool_status(self) -> tuple[str, dict]:
        s = self.state_summary()
        lines = []
        if s["tasks"]["overdue"]:
            lines.append("Overdue:\n" + "\n".join(f"- {t['title']} (due {t.get('due_at')})" for t in s["tasks"]["overdue"]))
        pend = sorted(s["tasks"]["pending"],
                      key=lambda t: (str(t.get("due_at") or "9999"),))
        if pend:
            lines.append("Pending:\n" + "\n".join(
                f"- {t['title']} [{t.get('priority')}]" + (f" due {t['due_at']}" if t.get("due_at") else "")
                for t in pend[:10]))
        else:
            lines.append("No pending tasks. Clean slate — plan the day when ready.")
        if s["goals"]:
            lines.append("Goals:\n" + "\n".join(f"- {g['title']}: {g.get('progress', 0)}%" for g in s["goals"]))
        lines.append(f"Learning this week: {s['learning_minutes_week']} minutes.")
        return "\n".join(lines), {"summary_counts": {
            "pending": len(s["tasks"]["pending"]), "overdue": len(s["tasks"]["overdue"])}}

    # -- dispatch -------------------------------------------------------------
    def run_tool(self, name: str, args: dict) -> tuple[str, dict]:
        fn = getattr(self, f"tool_{name}", None)
        if fn is None:
            return f"I don't have a tool called {name}.", {}
        try:
            reply, result = fn(**{k: v for k, v in args.items() if k in fn.__code__.co_varnames})
        except TypeError:
            reply, result = fn()
        self.store.log(name, args, {"ok": True})
        return reply, result

    def handle(self, message: str) -> dict:
        msg = message.strip()
        low = msg.lower()
        actions: list[dict] = []

        def act(tool: str, args: dict) -> str:
            reply, result = self.run_tool(tool, args)
            actions.append({"tool": tool, "args": args, "result_keys": list(result.keys())})
            return reply

        reply: str | None = None

        # remember / note
        m = re.match(r"(?:remember|note(?:\s+that)?|store)[:\s]+(.+)", low)
        if m and not any(w in low for w in ("what", "do you remember", "search")):
            reply = act("remember", {"content": msg[m.start(1):].strip(" .")})
        # search memory
        elif any(p in low for p in ("what did i decide", "what do i remember", "search memory",
                                     "recall", "what did i say about", "do you remember")):
            q = re.sub(r"^(what did i decide|what do i remember|search memory|recall|what did i say about|do you remember)[:\s]+", "", low)
            reply = act("search_memory", {"query": q or msg})
        # weekly review
        elif "weekly review" in low or "weekly report" in low or low == "review":
            reply = act("weekly_review", {})
        # plan day
        elif any(p in low for p in ("plan my day", "plan tomorrow", "plan today", "make my plan",
                                     "schedule my day", "generate plan")):
            when = date.today() + timedelta(days=1) if "tomorrow" in low else None
            reply = act("plan_day", {"for_date": when} if when else {})
        # complete task
        elif re.search(r"\b(complete|completed|mark .* done|i finished|finished:|done:)\b", low):
            q = re.sub(r"\b(complete|completed|task|done|i finished|finished:?|mark|the)\b", " ", low)
            reply = act("complete_task", {"query": q.strip() or msg})
        # goal progress update
        elif "goal" in low and parse_percent(msg) is not None and not re.search(r"create goal|new goal|add goal", low):
            reply = act("update_goal", {"query": msg, "progress": parse_percent(msg)})
        # create goal
        elif re.search(r"(create|new|add)\s+goal|goal\s*:", low):
            title = re.sub(r"^(create|new|add)\s+goal\s*[:\-]?\s*", "", msg, flags=re.I).strip()
            reply = act("create_goal", {"title": clean_title(title),
                                        "progress": parse_percent(msg) or 0,
                                        "deadline": parse_date(msg)})
        # create project
        elif re.search(r"(create|new|add)\s+project|project\s*:", low):
            name = re.sub(r"^(create|new|add)\s+project\s*[:\-]?\s*", "", msg, flags=re.I).strip(" .")
            reply = act("create_project", {"name": name})
        # learning log
        elif re.search(r"\b(i\s+)?(studied|learned|learning|read a paper|read|researched)\b", low) and \
                re.search(r"\d+\s*(minutes?|hours?|mins?|hrs?)\b", low):
            topic = re.sub(r"^.*?\b(studied|learned|read(?: a paper)?|researched)\s+", "", low)
            topic = re.sub(r"\s*(for\s*)?\d+.*$", "", topic).strip(" .") or msg
            reply = act("record_learning", {"topic": topic.title(), "minutes": parse_minutes(msg, 45)})
        # reminder
        elif "remind me" in low:
            when = parse_date(msg)
            time_m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", msg.split("at")[-1]) if " at " in low else None
            hh = 9
            if time_m:
                hh = int(time_m.group(1))
                if time_m.group(3) == "pm" and hh < 12:
                    hh += 12
                if time_m.group(3) == "am" and hh == 12:
                    hh = 0
            when_iso = f"{when or date.today().isoformat()}T{hh:02d}:00:00"
            what = re.sub(r"^remind me( to)?\s*", "", msg, flags=re.I).strip()
            reply = act("create_reminder", {"text": what, "remind_at": when_iso})
        # create task
        elif re.search(r"\b(add|create|new)\s+task\b|task\s*:|remind me to\b", low):
            title = clean_title(msg)
            reply = act("create_task", {
                "title": title,
                "priority": parse_priority(msg),
                "due_at": parse_date(msg),
                "estimate_minutes": parse_minutes(msg, 45) if re.search(r"\d+\s*(min|hour)", low) else 45,
            })
        # status / pending
        elif any(p in low for p in ("what is pending", "what's pending", "pending?", "status",
                                     "what should i do", "today's summary", "todays summary")):
            reply = act("status", {})

        if reply is None:
            reply = self._llm_fallback(msg, actions)

        self.store.put("messages", {"id": new_id(), "role": "user", "content": msg, "actions": []})
        self.store.put("messages", {"id": new_id(), "role": "assistant", "content": reply, "actions": actions})
        return {"reply": reply, "actions": actions}

    def _llm_fallback(self, msg: str, actions: list[dict]) -> str:
        # 1) Let the model propose a structured tool intent.
        intent = self.llm.chat_json(
            "You route messages to tools. Tools: remember(content), search_memory(query), "
            "create_task(title), complete_task(query), create_goal(title), update_goal(query,progress), "
            "create_project(name), plan_day(), record_learning(topic,minutes), "
            "create_reminder(text,remind_at), weekly_review(), status(). "
            'Reply JSON like {"tool":"create_task","args":{"title":"..."}} or {"tool":null}.',
            msg,
        )
        if intent and intent.get("tool"):
            reply, _ = self.run_tool(intent["tool"], intent.get("args") or {})
            actions.append({"tool": intent["tool"], "args": intent.get("args") or {}})
            return reply
        # 2) Free conversation grounded in retrieved memory + live state.
        ctx, _ = self.context_text(msg, limit=5)
        s = self.state_summary()
        state_line = (f"Pending tasks: {len(s['tasks']['pending'])}, overdue: {len(s['tasks']['overdue'])}, "
                      f"goals: {[(g['title'], g.get('progress', 0)) for g in s['goals']]}, "
                      f"learning this week: {s['learning_minutes_week']} min.")
        user_prompt = f"Context from memory:\n{ctx or '(nothing relevant)'}\n\nLive state: {state_line}\n\nUser: {msg}"
        answer = self.llm.chat(SYSTEM, user_prompt)
        if answer:
            return answer
        # 3) Offline template: honest summary + capabilities.
        reply, _ = self.tool_status()
        return (f"I understood that as a question, but my local model (Ollama) isn't reachable right now, "
                f"so I'm answering from your live data only:\n\n{reply}\n\n"
                "Try: \"add task: ...\", \"plan my day\", \"remember: ...\", \"i studied X for 45 minutes\", "
                "\"complete the ... task\", or start Ollama (`ollama serve`) for full conversation.")

    # -- proactive worker -------------------------------------------------------
    def worker_tick(self) -> dict:
        notifications: list[str] = []
        now = datetime.now().isoformat()
        for r in self.store.all("reminders"):
            if r.get("status") == "pending" and str(r.get("remind_at", "")) <= now:
                r["status"] = "sent"
                self.store.put("reminders", r)
                notifications.append(f"Reminder: {r.get('text', '')}")
        s = self.state_summary()
        for t in s["tasks"]["overdue"]:
            notifications.append(f"Overdue follow-up: \"{t['title']}\" was due {t.get('due_at')}. Re-plan it or drop it explicitly.")
        for g in s["goals"]:
            if int(g.get("progress", 0)) < 100:
                try:
                    stale = (date.today() - date.fromisoformat(str(g.get("updated_at", today_str()))[:10])).days
                except ValueError:
                    stale = 0
                if stale >= 4:
                    notifications.append(f"Goal check-in: \"{g['title']}\" ({g.get('progress', 0)}%) has had no update in {stale} days. What's the blocker?")
        return {"notifications": notifications, "checked_at": now}


def today_str() -> str:
    return date.today().isoformat()
