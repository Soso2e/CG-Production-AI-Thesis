# -*- coding: utf-8 -*-
"""Unit tests for MayaAgent SQLite conversation history store.

Author: Sona
"""
from __future__ import annotations

from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from MayaAgent.scripts.chat_history import ChatHistoryStore, TurnRecord


class ChatHistoryTests(unittest.TestCase):
    """Verify session CRUD, TurnRecord round-trip, and secret redaction."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = Path(self.temp.name) / "history.db"
        self.store = ChatHistoryStore(self.db_path)

    def test_session_turn_roundtrip_and_auto_title(self) -> None:
        sid = self.store.create_session()
        record = TurnRecord(
            turn_id="turn-1",
            turn_number=1,
            timestamp="12:00:00",
            mode="research",
            prompt="選択中のキャラクターメッシュをチェックしてください",
            answer="ポリゴン数を確認しました。",
            status="observed",
            tool_calls=2,
            tool_events=[
                {"time": "12:00:00", "kind": "tool_started", "target": "scene.selection", "detail": "{}"}
            ],
            claims=[{"text": "|mesh: triangles = 500 (measured)", "evidence_ids": ("ev-1",)}],
            unchecked=["lod.analyze:unavailable"],
            errors=[],
            plan_summary={"goal": "check", "risk": "LOW", "actions": ["inspect"]},
            executed_actions=[{"description": "none"}],
        )
        self.store.save_turn(sid, record)

        sessions = self.store.list_sessions()
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0]["id"], sid)
        self.assertEqual(sessions[0]["turn_count"], 1)
        self.assertIn("選択中のキャラクターメッシュ", sessions[0]["title"])

        loaded = self.store.load_turns(sid)
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0].turn_id, "turn-1")
        self.assertEqual(loaded[0].tool_calls, 2)
        self.assertEqual(loaded[0].claims[0]["evidence_ids"], ("ev-1",))
        self.assertEqual(loaded[0].plan_summary["risk"], "LOW")

    def test_redacts_secrets_and_deletes_sessions(self) -> None:
        sid = self.store.create_session("秘密テスト")
        record = TurnRecord(
            turn_id="turn-secret",
            turn_number=1,
            timestamp="12:05:00",
            mode="research",
            prompt="sk-supersecret12345678 を含む質問",
            answer="Bearer tokensecret999 の応答",
            status="observed",
        )
        self.store.save_turn(sid, record)

        conn = sqlite3.connect(str(self.db_path))
        try:
            row = conn.execute("SELECT prompt, answer FROM turns WHERE id = ?", ("turn-secret",)).fetchone()
        finally:
            conn.close()
        self.assertNotIn("sk-supersecret12345678", row[0])
        self.assertNotIn("tokensecret999", row[1])

        self.store.delete_session(sid)
        self.assertEqual(self.store.list_sessions(), [])
        self.assertEqual(self.store.load_turns(sid), [])


if __name__ == "__main__":
    unittest.main()
