"""SQLite storage for conversations, messages and leads."""

from __future__ import annotations

import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    last_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    text TEXT NOT NULL,
    answered INTEGER,          -- assistant rows: 1 answered from knowledge, 0 a gap
    mode TEXT,                 -- assistant rows: 'ai' or 'offline'
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, id);
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT,
    name TEXT NOT NULL,
    email TEXT,
    phone TEXT,
    interest TEXT,
    note TEXT,
    status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'contacted', 'won', 'lost')),
    created_at TEXT NOT NULL
);
"""

LEAD_STATUSES = ("new", "contacted", "won", "lost")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(SCHEMA)

    def _exec(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    def _all(self, sql: str, params: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    # --- conversations ------------------------------------------------------
    def ensure_conversation(self, conversation_id: str | None, at: str | None = None) -> str:
        at = at or now()
        if conversation_id and self._all("SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)):
            return conversation_id
        cid = uuid.uuid4().hex
        self._exec("INSERT INTO conversations (id, started_at, last_at) VALUES (?, ?, ?)", (cid, at, at))
        return cid

    def add_message(self, conversation_id: str, role: str, text: str,
                    answered: bool | None = None, mode: str | None = None, at: str | None = None) -> None:
        at = at or now()
        self._exec(
            "INSERT INTO messages (conversation_id, role, text, answered, mode, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (conversation_id, role, text, None if answered is None else int(answered), mode, at),
        )
        self._exec("UPDATE conversations SET last_at = ? WHERE id = ?", (at, conversation_id))

    def history(self, conversation_id: str) -> list[dict]:
        return self._all(
            "SELECT role, text, answered, created_at FROM messages WHERE conversation_id = ? ORDER BY id",
            (conversation_id,),
        )

    def recent_conversations(self, limit: int = 20) -> list[dict]:
        return self._all(
            """SELECT c.id, c.started_at, c.last_at,
                      (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id AND m.role = 'user') AS questions,
                      (SELECT text FROM messages m WHERE m.conversation_id = c.id AND m.role = 'user'
                       ORDER BY m.id LIMIT 1) AS first_question,
                      EXISTS (SELECT 1 FROM leads l WHERE l.conversation_id = c.id) AS has_lead
               FROM conversations c ORDER BY c.last_at DESC LIMIT ?""",
            (limit,),
        )

    # --- leads --------------------------------------------------------------
    def add_lead(self, *, conversation_id: str | None, name: str, email: str | None, phone: str | None,
                 interest: str | None, note: str | None, at: str | None = None, status: str = "new") -> int:
        cur = self._exec(
            """INSERT INTO leads (conversation_id, name, email, phone, interest, note, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (conversation_id, name, email, phone, interest, note, status, at or now()),
        )
        return int(cur.lastrowid)

    def leads(self) -> list[dict]:
        return self._all("SELECT * FROM leads ORDER BY id DESC")

    def set_lead_status(self, lead_id: int, status: str) -> bool:
        if status not in LEAD_STATUSES:
            raise ValueError(status)
        return self._exec("UPDATE leads SET status = ? WHERE id = ?", (status, lead_id)).rowcount > 0

    # --- insights -----------------------------------------------------------
    def unanswered(self, limit: int = 25) -> list[dict]:
        """Visitor questions the assistant could not answer, repeats grouped: the owner's FAQ to-do list."""
        return self._all(
            """SELECT MAX(q.text) AS question, COUNT(*) AS times, MAX(q.created_at) AS created_at
               FROM messages a
               JOIN messages q ON q.id = (SELECT MAX(id) FROM messages
                                          WHERE conversation_id = a.conversation_id AND role = 'user' AND id < a.id)
               WHERE a.role = 'assistant' AND a.answered = 0
               GROUP BY LOWER(TRIM(q.text, ' ?!.'))
               ORDER BY times DESC, created_at DESC LIMIT ?""",
            (limit,),
        )

    def stats(self) -> dict:
        one = lambda sql: self._all(sql)[0]["n"]  # noqa: E731
        replies = one("SELECT COUNT(*) AS n FROM messages WHERE role = 'assistant'")
        answered = one("SELECT COUNT(*) AS n FROM messages WHERE role = 'assistant' AND answered = 1")
        return {
            "conversations": one("SELECT COUNT(*) AS n FROM conversations"),
            "questions": one("SELECT COUNT(*) AS n FROM messages WHERE role = 'user'"),
            "answer_rate": round(100 * answered / replies) if replies else None,
            "leads_total": one("SELECT COUNT(*) AS n FROM leads"),
            "leads_new": one("SELECT COUNT(*) AS n FROM leads WHERE status = 'new'"),
        }
