"""Storage layer with one interface, two backends.

- LocalStore: SQLite JSON documents + embedding chunks. Zero setup, works offline.
- SupabaseStore: Supabase PostgREST (fos_* tables) + fos_hybrid_search RPC.

Records are plain dicts. Collections: profile, memories, projects, goals,
tasks, plans, learning, reminders, jobs, logs, messages.
"""
import json
import sqlite3
import threading
import uuid
from pathlib import Path

import httpx

import config
from llm import cosine

TABLES = {
    "profile": "fos_user_profiles",
    "memories": "fos_memory_items",
    "projects": "fos_projects",
    "goals": "fos_goals",
    "tasks": "fos_tasks",
    "plans": "fos_daily_plans",
    "learning": "fos_learning_logs",
    "reminders": "fos_reminders",
    "jobs": "fos_jobs",
    "logs": "fos_action_logs",
    "messages": "fos_messages",
    "calendar": "fos_calendar_events",
    "automations": "fos_automation_rules",
}
# Column whitelist per table for Supabase; anything else is folded into `data`.
COLUMNS = {
    "fos_user_profiles": {"id", "display_name", "preferences", "data", "created_at", "updated_at"},
    "fos_memory_items": {"id", "category", "title", "content", "data", "created_at", "updated_at"},
    "fos_projects": {"id", "name", "status", "data", "created_at", "updated_at"},
    "fos_goals": {"id", "title", "status", "progress", "data", "created_at", "updated_at"},
    "fos_tasks": {"id", "title", "status", "priority", "due_at", "estimate_minutes", "data",
                  "created_at", "updated_at", "completed_at"},
    "fos_daily_plans": {"id", "plan_date", "data", "created_at", "updated_at"},
    "fos_learning_logs": {"id", "topic", "minutes", "data", "created_at"},
    "fos_reminders": {"id", "text", "remind_at", "status", "data", "created_at"},
    "fos_jobs": {"id", "kind", "payload", "status", "run_after", "created_at", "done_at"},
    "fos_action_logs": {"id", "tool", "input", "output", "created_at"},
    "fos_messages": {"id", "role", "content", "actions", "created_at"},
    "fos_calendar_events": {"id", "uid", "title", "starts_at", "ends_at", "location", "data",
                            "created_at", "updated_at"},
    "fos_automation_rules": {"id", "name", "kind", "schedule", "enabled", "data",
                             "created_at", "updated_at"},
}


def new_id() -> str:
    return str(uuid.uuid4())


def now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


class LocalStore:
    name = "local-sqlite"

    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS docs (collection TEXT, id TEXT, data TEXT, "
            "updated_at TEXT, PRIMARY KEY (collection, id))"
        )
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS chunks (memory_id TEXT, chunk_text TEXT, "
            "embedding TEXT, model TEXT, created_at TEXT)"
        )
        self._conn.commit()

    def all(self, coll: str) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT data FROM docs WHERE collection=? ORDER BY updated_at", (coll,)
            ).fetchall()
        return [json.loads(r[0]) for r in rows]

    def get(self, coll: str, rid: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT data FROM docs WHERE collection=? AND id=?", (coll, rid)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, coll: str, record: dict) -> dict:
        record = dict(record)
        record.setdefault("id", new_id())
        record.setdefault("created_at", now_iso())
        record["updated_at"] = now_iso()
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO docs VALUES (?,?,?,?)",
                (coll, record["id"], json.dumps(record), record["updated_at"]),
            )
            self._conn.commit()
        return record

    def delete(self, coll: str, rid: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM docs WHERE collection=? AND id=?", (coll, rid)
            )
            if coll == "memories":
                self._conn.execute("DELETE FROM chunks WHERE memory_id=?", (rid,))
            self._conn.commit()
            return cur.rowcount > 0

    def add_chunk(self, memory_id: str, text: str, embedding: list[float], model: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO chunks VALUES (?,?,?,?,?)",
                (memory_id, text, json.dumps(embedding), model, now_iso()),
            )
            self._conn.commit()

    def search_chunks(self, query: str, embedding: list[float], provider: str, limit: int = 8) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT memory_id, chunk_text, embedding, model FROM chunks"
            ).fetchall()
        mems = {m["id"]: m for m in self.all("memories")}
        q_tokens = set(query.lower().split())
        scored = []
        for mid, text, emb_json, model in rows:
            if model != provider:
                continue
            sim = cosine(embedding, json.loads(emb_json))
            toks = set(text.lower().split())
            kw = len(q_tokens & toks) / max(len(q_tokens | toks), 1)
            m = mems.get(mid, {})
            scored.append({
                "memory_id": mid, "chunk_text": text,
                "category": m.get("category", "other"), "title": m.get("title", ""),
                "score": round(0.7 * sim + 0.3 * kw, 4),
            })
        scored.sort(key=lambda r: -r["score"])
        return scored[:limit]

    def log(self, tool: str, inp: dict, out: dict) -> None:
        self.put("logs", {"id": new_id(), "tool": tool, "input": inp, "output": out})

    def export_chunks(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT memory_id, chunk_text, embedding, model FROM chunks"
            ).fetchall()
        return [{"memory_id": m, "chunk_text": t, "embedding": json.loads(e), "model": md}
                for m, t, e, md in rows]

    def replace_chunks(self, memory_id: str, chunks: list[dict]) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM chunks WHERE memory_id=?", (memory_id,))
            for c in chunks:
                self._conn.execute(
                    "INSERT INTO chunks VALUES (?,?,?,?,?)",
                    (memory_id, c["chunk_text"], json.dumps(c["embedding"]), c.get("model", "bge-m3"), now_iso()),
                )
            self._conn.commit()


class SupabaseStore:
    name = "supabase"

    def __init__(self, url: str, secret_key: str):
        self.base = f"{url.rstrip('/')}/rest/v1"
        self.headers = {
            "apikey": secret_key,
            "Authorization": f"Bearer {secret_key}",
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        }

    def _req(self, method: str, path: str, **kw) -> httpx.Response:
        r = httpx.request(method, f"{self.base}/{path}", headers=self.headers, timeout=30.0, **kw)
        r.raise_for_status()
        return r

    def _payload(self, coll: str, record: dict) -> dict:
        table = TABLES[coll]
        cols = COLUMNS[table]
        row: dict = {}
        extra = {}
        for k, v in record.items():
            if k in cols:
                row[k] = v
            else:
                extra[k] = v
        if extra:
            data = dict(row.get("data") or {})
            data.update(extra)
            row["data"] = data
        return row

    def _row_to_record(self, coll: str, row: dict) -> dict:
        rec = dict(row)
        data = rec.pop("data", None)
        if isinstance(data, dict):
            for k, v in data.items():
                rec.setdefault(k, v)
        return rec

    def all(self, coll: str) -> list[dict]:
        rows = self._req("GET", f"{TABLES[coll]}?select=*&order=created_at.asc").json()
        return [self._row_to_record(coll, r) for r in rows]

    def get(self, coll: str, rid: str) -> dict | None:
        rows = self._req("GET", f"{TABLES[coll]}?select=*&id=eq.{rid}").json()
        return self._row_to_record(coll, rows[0]) if rows else None

    def put(self, coll: str, record: dict) -> dict:
        record = dict(record)
        record.setdefault("id", new_id())
        record.setdefault("created_at", now_iso())
        record["updated_at"] = now_iso()
        row = self._payload(coll, record)
        try:
            rows = self._req("PATCH", f"{TABLES[coll]}?id=eq.{record['id']}", json=row).json()
        except httpx.HTTPStatusError:
            rows = []
        if not rows:
            rows = self._req("POST", TABLES[coll], json=row).json()
        return self._row_to_record(coll, rows[0]) if rows else record

    def delete(self, coll: str, rid: str) -> bool:
        r = self._req("DELETE", f"{TABLES[coll]}?id=eq.{rid}")
        return r.status_code < 300

    def add_chunk(self, memory_id: str, text: str, embedding: list[float], model: str) -> None:
        self._req("POST", "fos_memory_chunks", json={
            "memory_id": memory_id,
            "chunk_text": text,
            "embedding": "[" + ",".join(repr(float(x)) for x in embedding) + "]",
            "embedding_model": model,
        })

    def search_chunks(self, query: str, embedding: list[float], provider: str, limit: int = 8) -> list[dict]:
        if provider == "bge-m3":
            try:
                rows = self._req("POST", "rpc/fos_hybrid_search", json={
                    "p_query_text": query, "p_embedding": embedding,
                    "p_count": limit, "p_model": provider,
                }).json()
                return [{
                    "memory_id": r["memory_id"], "chunk_text": r["chunk_text"],
                    "category": r.get("category", "other"), "title": r.get("title", ""),
                    "score": round(float(r.get("score", 0)), 4),
                } for r in rows]
            except Exception:
                pass
        # Offline fallback embeddings: rank keyword overlap locally over chunk texts.
        try:
            rows = self._req("GET", "fos_memory_chunks?select=memory_id,chunk_text&order=created_at.desc&limit=300").json()
        except Exception:
            return []
        mems = {m["id"]: m for m in self.all("memories")}
        qt = set(query.lower().split())
        scored = []
        for r in rows:
            toks = set(str(r["chunk_text"]).lower().split())
            score = len(qt & toks) / max(len(qt | toks), 1)
            if score <= 0:
                continue
            m = mems.get(r["memory_id"], {})
            scored.append({"memory_id": r["memory_id"], "chunk_text": r["chunk_text"],
                           "category": m.get("category", "other"), "title": m.get("title", ""),
                           "score": round(score, 4)})
        scored.sort(key=lambda x: -x["score"])
        return scored[:limit]

    def log(self, tool: str, inp: dict, out: dict) -> None:
        try:
            self.put("logs", {"id": new_id(), "tool": tool, "input": inp, "output": out})
        except Exception:
            pass

    def export_chunks(self) -> list[dict]:
        try:
            rows = self._req("GET", "fos_memory_chunks?select=memory_id,chunk_text,embedding,embedding_model&limit=5000").json()
        except Exception:
            return []
        out = []
        for r in rows:
            emb = r.get("embedding")
            if isinstance(emb, str):
                try:
                    emb = [float(x) for x in emb.strip("[]").split(",") if x]
                except ValueError:
                    emb = []
            out.append({"memory_id": r["memory_id"], "chunk_text": r["chunk_text"],
                        "embedding": emb or [], "model": r.get("embedding_model", "bge-m3")})
        return out

    def replace_chunks(self, memory_id: str, chunks: list[dict]) -> None:
        try:
            self._req("DELETE", f"fos_memory_chunks?memory_id=eq.{memory_id}")
        except Exception:
            pass
        for c in chunks:
            if c.get("embedding"):
                self.add_chunk(memory_id, c["chunk_text"], c["embedding"], c.get("model", "bge-m3"))


def make_store() -> LocalStore | SupabaseStore:
    if config.SUPABASE_URL and config.SUPABASE_SECRET_KEY:
        try:
            store = SupabaseStore(config.SUPABASE_URL, config.SUPABASE_SECRET_KEY)
            store.all("tasks")  # fail fast to local if unreachable/misconfigured
            return store
        except Exception:
            return LocalStore(config.DB_PATH)
    return LocalStore(config.DB_PATH)
