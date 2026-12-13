"""Local SQLite job checkpoints. No credentials, raw scripts or scene dumps in audit."""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from .protocol import clean, encode


class JobStore:
    def __init__(self, path, secrets=()):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.secrets = secrets
        with closing(self.connect()) as db:
            with db:
                db.executescript("""
                    CREATE TABLE IF NOT EXISTS runs (
                        id TEXT PRIMARY KEY, updated REAL NOT NULL, state TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS events (
                        id INTEGER PRIMARY KEY, run_id TEXT NOT NULL,
                        at REAL NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL);
                """)
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def connect(self):
        return sqlite3.connect(str(self.path), timeout=5)

    def save(self, state, kind, detail):
        with closing(self.connect()) as db:
            with db:
                db.execute(
                    "INSERT OR REPLACE INTO runs VALUES (?,?,?)",
                    (state["id"], time.time(), encode(clean(state, self.secrets))),
                )
                db.execute(
                    "INSERT INTO events(run_id,at,kind,detail) VALUES (?,?,?,?)",
                    (
                        state["id"],
                        time.time(),
                        kind,
                        encode(clean(detail, self.secrets)),
                    ),
                )

    def recent(self, limit=30):
        with closing(self.connect()) as db:
            return [
                json.loads(row[0])
                for row in db.execute(
                    "SELECT state FROM runs ORDER BY updated DESC LIMIT ?", (limit,)
                )
            ]
