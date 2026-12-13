# -*- coding: utf-8 -*-
"""SQLite-backed conversation history and turn record persistence for MayaAgent.

Author: Sona
"""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional
import uuid

from .protocol import clean


@dataclass
class TurnRecord:
    """Stores one completed user-assistant turn and any tool execution details."""

    turn_id: str
    turn_number: int
    timestamp: str
    mode: str
    prompt: str
    answer: str
    status: str
    tool_calls: int = 0
    tool_events: List[Dict[str, Any]] = field(default_factory=list)
    claims: List[Dict[str, Any]] = field(default_factory=list)
    unchecked: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    plan_summary: Optional[Dict[str, Any]] = None
    executed_actions: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def has_tool_details(self) -> bool:
        """Return True if any tool, action, plan, or evidence was recorded."""
        return bool(
            self.tool_events
            or self.tool_calls > 0
            or self.executed_actions
            or self.plan_summary
            or self.claims
        )

    @property
    def tool_detail_count(self) -> int:
        """Return a display count of executed tool items for badges and buttons."""
        tool_starts = sum(1 for item in self.tool_events if item.get("kind") == "tool_started")
        count = max(self.tool_calls, tool_starts, len(self.executed_actions))
        if count == 0 and self.has_tool_details:
            return len(self.tool_events) or len(self.claims) or 1
        return count


def default_history_db_path() -> Path:
    """Return the default SQLite path for persisted MayaAgent conversations.

    Returns:
        Path to maya_agent_chat_history.db in SonaTools preferences.
    """
    override = os.environ.get("SONATOOLS_PREFS_DIR")
    if override:
        root = Path(override)
    elif os.environ.get("MAYA_APP_DIR"):
        root = Path(os.environ["MAYA_APP_DIR"]) / "SonaTools" / "prefs"
    else:
        root = Path.home() / "maya" / "SonaTools" / "prefs"
    return root / "maya_agent_chat_history.db"


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _derive_session_title(prompt: str) -> str:
    first_line = (prompt or "").strip().splitlines()[0] if (prompt or "").strip() else "新しい会話"
    if len(first_line) > 28:
        return first_line[:28] + "..."
    return first_line or "新しい会話"


class ChatHistoryStore:
    """Persistent SQLite storage for MayaAgent chat sessions and tool details."""

    def __init__(self, path: Optional[Path | str] = None) -> None:
        """Initialize the SQLite database schema and file permissions.

        Args:
            path: Optional SQLite file path override.
        """
        self.path = Path(path) if path is not None else default_history_db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db:
            with db:
                db.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS sessions (
                        id TEXT PRIMARY KEY,
                        title TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS turns (
                        id TEXT PRIMARY KEY,
                        session_id TEXT NOT NULL,
                        turn_number INTEGER NOT NULL,
                        timestamp TEXT NOT NULL,
                        mode TEXT NOT NULL,
                        prompt TEXT NOT NULL,
                        answer TEXT NOT NULL,
                        status TEXT NOT NULL,
                        tool_calls INTEGER NOT NULL,
                        payload_json TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_turns_session_order
                        ON turns (session_id, turn_number);
                    """
                )
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=5)
        conn.row_factory = sqlite3.Row
        return conn

    def create_session(self, title: str = "新しい会話") -> str:
        """Create a new conversation session and return its unique ID.

        Args:
            title: Initial session display title.

        Returns:
            Newly generated session ID string.
        """
        session_id = uuid.uuid4().hex
        now = _now_iso()
        safe_title = str(clean(title))[:80] or "新しい会話"
        with closing(self._connect()) as db:
            with db:
                db.execute(
                    "INSERT INTO sessions (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                    (session_id, safe_title, now, now),
                )
        return session_id

    def list_sessions(self, limit: int = 50) -> List[Dict[str, Any]]:
        """List saved sessions ordered by most recently updated first.

        Args:
            limit: Maximum number of sessions to return.

        Returns:
            List of dictionaries with session metadata and turn counts.
        """
        with closing(self._connect()) as db:
            rows = db.execute(
                """
                SELECT s.id, s.title, s.created_at, s.updated_at, COUNT(t.id) AS turn_count
                FROM sessions AS s
                LEFT JOIN turns AS t ON t.session_id = s.id
                GROUP BY s.id
                ORDER BY s.updated_at DESC, s.rowid DESC
                LIMIT ?
                """,
                (max(1, int(limit)),),
            ).fetchall()
        return [
            {
                "id": str(row["id"]),
                "title": str(row["title"]),
                "created_at": str(row["created_at"]),
                "updated_at": str(row["updated_at"]),
                "turn_count": int(row["turn_count"]),
            }
            for row in rows
        ]

    def save_turn(self, session_id: str, record: TurnRecord) -> None:
        """Persist one TurnRecord inside the specified session.

        Args:
            session_id: Target session ID.
            record: Completed TurnRecord to store.
        """
        now = _now_iso()
        safe_prompt = str(clean(record.prompt))
        safe_answer = str(clean(record.answer))
        payload = clean(
            {
                "tool_events": list(record.tool_events),
                "claims": [
                    {
                        "text": str(c.get("text", "")),
                        "evidence_ids": list(c.get("evidence_ids", ())),
                    }
                    for c in record.claims
                ],
                "unchecked": list(record.unchecked),
                "errors": list(record.errors),
                "plan_summary": record.plan_summary,
                "executed_actions": list(record.executed_actions),
            }
        )
        payload_json = json.dumps(payload, ensure_ascii=False)
        auto_title = _derive_session_title(safe_prompt)

        with closing(self._connect()) as db:
            with db:
                row = db.execute("SELECT title FROM sessions WHERE id = ?", (session_id,)).fetchone()
                if row is None:
                    db.execute(
                        "INSERT INTO sessions (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                        (session_id, auto_title, now, now),
                    )
                else:
                    next_title = auto_title if row["title"] == "新しい会話" else row["title"]
                    db.execute(
                        "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?",
                        (next_title, now, session_id),
                    )

                db.execute(
                    """
                    INSERT OR REPLACE INTO turns
                        (id, session_id, turn_number, timestamp, mode, prompt, answer, status, tool_calls, payload_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.turn_id,
                        session_id,
                        int(record.turn_number),
                        str(record.timestamp),
                        str(record.mode),
                        safe_prompt,
                        safe_answer,
                        str(record.status),
                        int(record.tool_calls),
                        payload_json,
                    ),
                )

    def load_turns(self, session_id: str) -> List[TurnRecord]:
        """Load all turns belonging to a session in chronological order.

        Args:
            session_id: Session ID to load.

        Returns:
            Ordered list of TurnRecord instances.
        """
        with closing(self._connect()) as db:
            rows = db.execute(
                """
                SELECT id, turn_number, timestamp, mode, prompt, answer, status, tool_calls, payload_json
                FROM turns
                WHERE session_id = ?
                ORDER BY turn_number ASC
                """,
                (session_id,),
            ).fetchall()

        records: List[TurnRecord] = []
        for row in rows:
            try:
                payload = json.loads(row["payload_json"])
                if not isinstance(payload, dict):
                    payload = {}
            except (ValueError, TypeError):
                payload = {}

            claims = [
                {
                    "text": str(c.get("text", "")),
                    "evidence_ids": tuple(c.get("evidence_ids", ())),
                }
                for c in payload.get("claims", [])
                if isinstance(c, dict)
            ]
            records.append(
                TurnRecord(
                    turn_id=str(row["id"]),
                    turn_number=int(row["turn_number"]),
                    timestamp=str(row["timestamp"]),
                    mode=str(row["mode"]),
                    prompt=str(row["prompt"]),
                    answer=str(row["answer"]),
                    status=str(row["status"]),
                    tool_calls=int(row["tool_calls"]),
                    tool_events=list(payload.get("tool_events", [])),
                    claims=claims,
                    unchecked=[str(u) for u in payload.get("unchecked", [])],
                    errors=[str(e) for e in payload.get("errors", [])],
                    plan_summary=payload.get("plan_summary"),
                    executed_actions=list(payload.get("executed_actions", [])),
                )
            )
        return records

    def delete_session(self, session_id: str) -> None:
        """Delete a session and all of its stored turns.

        Args:
            session_id: Session ID to remove.
        """
        with closing(self._connect()) as db:
            with db:
                db.execute("DELETE FROM turns WHERE session_id = ?", (session_id,))
                db.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
