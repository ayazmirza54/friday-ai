"""SQLite persistence: conversations, long-term memories, audit trail, settings.

One connection guarded by a lock. Every query is short, so calls are made
directly from request handlers without a thread pool.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

MEMORY_CATEGORIES = (
    "preference",
    "fact",
    "project",
    "application",
    "instruction",
    "recurring_task",
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id, id);
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    conversation_id TEXT,
    tool TEXT NOT NULL,
    arguments TEXT NOT NULL,
    risk TEXT NOT NULL,
    decision TEXT NOT NULL,
    outcome TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    duration_ms INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

_FTS_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts
    USING fts5(content, content='memories', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
    INSERT INTO memories_fts(rowid, content) VALUES (new.id, new.content);
END;
CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, content) VALUES ('delete', old.id, old.content);
END;
CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, content) VALUES ('delete', old.id, old.content);
    INSERT INTO memories_fts(rowid, content) VALUES (new.id, new.content);
END;
"""

_STOPWORDS = frozenset(
    "a an and are as at be but by can do for from have how i in is it me my of on or "
    "please so that the this to was what when where which who will with you your".split()
)


class Store:
    def __init__(self, path: Path | str):
        self._lock = threading.RLock()
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.executescript(_SCHEMA)
        try:
            self._db.executescript(_FTS_SCHEMA)
            self.fts_enabled = True
        except sqlite3.OperationalError:  # SQLite built without FTS5
            self.fts_enabled = False
        self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _run(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._db.execute(sql, params)
            self._db.commit()
            return cur

    def _all(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, params).fetchall()]

    # --- conversations ----------------------------------------------------
    def create_conversation(self, title: str = "") -> str:
        cid = uuid.uuid4().hex
        now = time.time()
        self._run(
            "INSERT INTO conversations(id, title, created_at, updated_at) VALUES (?,?,?,?)",
            (cid, title, now, now),
        )
        return cid

    def conversation_exists(self, cid: str) -> bool:
        return bool(self._all("SELECT 1 FROM conversations WHERE id = ?", (cid,)))

    def list_conversations(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM conversations ORDER BY updated_at DESC LIMIT ?", (limit,))

    def delete_conversation(self, cid: str) -> bool:
        return self._run("DELETE FROM conversations WHERE id = ?", (cid,)).rowcount > 0

    def add_message(self, cid: str, role: str, content: str) -> int:
        now = time.time()
        with self._lock:
            cur = self._run(
                "INSERT INTO messages(conversation_id, role, content, created_at) VALUES (?,?,?,?)",
                (cid, role, content, now),
            )
            self._run(
                "UPDATE conversations SET updated_at = ?, "
                "title = CASE WHEN title = '' AND ? = 'user' THEN ? ELSE title END WHERE id = ?",
                (now, role, content[:80], cid),
            )
            return int(cur.lastrowid or 0)

    def get_messages(self, cid: str, limit: int | None = None) -> list[dict[str, Any]]:
        if limit is None:
            return self._all("SELECT * FROM messages WHERE conversation_id = ? ORDER BY id", (cid,))
        rows = self._all(
            "SELECT * FROM messages WHERE conversation_id = ? ORDER BY id DESC LIMIT ?",
            (cid, limit),
        )
        return rows[::-1]

    # --- memories ---------------------------------------------------------
    def add_memory(self, content: str, category: str = "fact") -> dict[str, Any]:
        if category not in MEMORY_CATEGORIES:
            raise ValueError(f"Unknown memory category: {category}")
        content = content.strip()
        if not content:
            raise ValueError("Memory content is empty")
        now = time.time()
        cur = self._run(
            "INSERT INTO memories(category, content, created_at, updated_at) VALUES (?,?,?,?)",
            (category, content, now, now),
        )
        return self.get_memory(int(cur.lastrowid or 0))  # type: ignore[return-value]

    def get_memory(self, memory_id: int) -> dict[str, Any] | None:
        rows = self._all("SELECT * FROM memories WHERE id = ?", (memory_id,))
        return rows[0] if rows else None

    def list_memories(self, category: str | None = None) -> list[dict[str, Any]]:
        if category:
            return self._all(
                "SELECT * FROM memories WHERE category = ? ORDER BY updated_at DESC", (category,)
            )
        return self._all("SELECT * FROM memories ORDER BY updated_at DESC")

    def update_memory(
        self, memory_id: int, content: str | None = None, category: str | None = None
    ) -> dict[str, Any] | None:
        current = self.get_memory(memory_id)
        if current is None:
            return None
        if category is not None and category not in MEMORY_CATEGORIES:
            raise ValueError(f"Unknown memory category: {category}")
        new_content = (content if content is not None else current["content"]).strip()
        if not new_content:
            raise ValueError("Memory content is empty")
        self._run(
            "UPDATE memories SET content = ?, category = ?, updated_at = ? WHERE id = ?",
            (new_content, category or current["category"], time.time(), memory_id),
        )
        return self.get_memory(memory_id)

    def delete_memory(self, memory_id: int) -> bool:
        return self._run("DELETE FROM memories WHERE id = ?", (memory_id,)).rowcount > 0

    def clear_memories(self) -> int:
        return self._run("DELETE FROM memories").rowcount

    def search_memories(self, query: str, limit: int = 8) -> list[dict[str, Any]]:
        """Keyword retrieval (BM25 via FTS5, LIKE fallback)."""
        terms = [t for t in re.findall(r"\w+", query.lower()) if t not in _STOPWORDS and len(t) > 1]
        if not terms:
            return []
        terms = terms[:12]
        if self.fts_enabled:
            match = " OR ".join(f'"{t}"*' for t in terms)
            try:
                return self._all(
                    "SELECT m.* FROM memories_fts f JOIN memories m ON m.id = f.rowid "
                    "WHERE memories_fts MATCH ? ORDER BY bm25(memories_fts) LIMIT ?",
                    (match, limit),
                )
            except sqlite3.OperationalError:
                pass
        clause = " OR ".join("lower(content) LIKE ?" for _ in terms)
        return self._all(
            f"SELECT * FROM memories WHERE {clause} ORDER BY updated_at DESC LIMIT ?",  # noqa: S608
            (*[f"%{t}%" for t in terms], limit),
        )

    # --- audit ------------------------------------------------------------
    def add_audit(
        self,
        *,
        tool: str,
        arguments: dict[str, Any],
        risk: str,
        decision: str,
        outcome: str,
        detail: str = "",
        duration_ms: int = 0,
        conversation_id: str | None = None,
    ) -> int:
        cur = self._run(
            "INSERT INTO audit(ts, conversation_id, tool, arguments, risk, decision, outcome, "
            "detail, duration_ms) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                time.time(),
                conversation_id,
                tool,
                json.dumps(arguments, default=str)[:4000],
                risk,
                decision,
                outcome,
                detail[:2000],
                duration_ms,
            ),
        )
        return int(cur.lastrowid or 0)

    def list_audit(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = self._all("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))
        for row in rows:
            row["arguments"] = json.loads(row["arguments"])
        return rows

    # --- settings ---------------------------------------------------------
    def get_setting(self, key: str, default: Any = None) -> Any:
        rows = self._all("SELECT value FROM settings WHERE key = ?", (key,))
        return json.loads(rows[0]["value"]) if rows else default

    def set_setting(self, key: str, value: Any) -> None:
        self._run(
            "INSERT INTO settings(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, json.dumps(value)),
        )

    # --- export -----------------------------------------------------------
    def export_all(self) -> dict[str, Any]:
        conversations = self.list_conversations(limit=10_000)
        for conv in conversations:
            conv["messages"] = self.get_messages(conv["id"])
        return {
            "exported_at": time.time(),
            "memories": self.list_memories(),
            "conversations": conversations,
        }
