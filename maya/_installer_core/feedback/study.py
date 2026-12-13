"""Local-only controlled-study capture. Never transmits participant or task labels.

The existing opt-in feedback pipeline is separate. Study runs can be recorded
without enabling network telemetry; CSV export is an explicit local action.
"""
from __future__ import annotations

import csv
import json
import re
import sqlite3
import threading
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

LABEL = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
CONDITIONS = frozenset(("manual", "ai_assisted", "tool_direct", "baseline"))
OUTCOMES = frozenset(("running", "completed", "partial", "error", "cancelled", "blocked", "timeout", "interrupted"))


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class StudyStore:
    """One active local study session per OS user; no background/network access."""

    def __init__(self, database_path):
        self.path = Path(database_path)
        self._lock = threading.RLock()
        with closing(self._db()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS study_sessions (
                    id TEXT PRIMARY KEY, participant TEXT NOT NULL, task TEXT NOT NULL,
                    condition TEXT NOT NULL, started_at TEXT NOT NULL,
                    stopped_at TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1);
                CREATE TABLE IF NOT EXISTS study_runs (
                    id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
                    tool TEXT NOT NULL, operation TEXT NOT NULL,
                    started_at TEXT NOT NULL, finished_at TEXT NOT NULL DEFAULT '',
                    outcome TEXT NOT NULL DEFAULT 'running', duration_ms INTEGER NOT NULL DEFAULT 0,
                    metrics_json TEXT NOT NULL DEFAULT '{}',
                    rating INTEGER, achieved TEXT,
                    FOREIGN KEY(session_id) REFERENCES study_sessions(id));
            """)
            if "cloud" not in {r[1] for r in db.execute("PRAGMA table_info(study_sessions)")}:
                db.execute("ALTER TABLE study_sessions ADD COLUMN cloud INTEGER NOT NULL DEFAULT 0")

    def _db(self):
        return sqlite3.connect(str(self.path), timeout=5)

    def active(self):
        with self._lock, closing(self._db()) as db:
            row = db.execute(
                "SELECT id,participant,task,condition,started_at,cloud FROM study_sessions WHERE active=1 "
                "ORDER BY rowid DESC LIMIT 1").fetchone()
        return dict(zip(("id", "participant", "task", "condition", "started_at", "cloud"), row)) if row else None

    def start(self, participant, task, condition, *, cloud=False):
        if not LABEL.fullmatch(participant) or not LABEL.fullmatch(task):
            raise ValueError("匿名IDとタスクIDは英数字・_- の1〜40文字で入力してください")
        if cloud and (not re.fullmatch(r"P[0-9]{1,8}", participant) or not re.fullmatch(r"(?:CHECK|LOD|AGENT|TASK)_[0-9]{1,8}", task)):
            raise ValueError("クラウド研究は P001 / CHECK_01・LOD_01・AGENT_01・TASK_01 形式で入力してください")
        if condition not in CONDITIONS:
            raise ValueError("未対応の比較条件です")
        with self._lock, closing(self._db()) as db, db:
            db.execute("UPDATE study_sessions SET active=0,stopped_at=? WHERE active=1", (utc_now(),))
            sid = uuid.uuid4().hex
            db.execute("INSERT INTO study_sessions(id,participant,task,condition,started_at,cloud) "
                       "VALUES(?,?,?,?,?,?)", (sid, participant, task, condition, utc_now(), int(bool(cloud))))
        return sid

    def stop(self):
        with self._lock, closing(self._db()) as db, db:
            db.execute("UPDATE study_sessions SET active=0,stopped_at=? WHERE active=1", (utc_now(),))

    def delete_all(self):
        """Permanently erase local study labels, runs and ratings (not remote product feedback)."""
        with self._lock, closing(self._db()) as db, db:
            db.execute("DELETE FROM study_runs")
            db.execute("DELETE FROM study_sessions")

    def begin(self, run_id, tool, operation, metrics=None):
        with self._lock, closing(self._db()) as db, db:
            row = db.execute("SELECT id FROM study_sessions WHERE active=1 ORDER BY rowid DESC LIMIT 1").fetchone()
            if not row:
                return False
            db.execute("INSERT INTO study_runs(id,session_id,tool,operation,started_at,metrics_json) "
                       "VALUES(?,?,?,?,?,?)",
                       (run_id, row[0], tool, operation, utc_now(), json.dumps(metrics or {}, ensure_ascii=False)))
        return True

    def update_metrics(self, run_id, metrics):
        """Keep post-run adoption and incremental measurements in the local CSV."""
        with self._lock, closing(self._db()) as db, db:
            row = db.execute("SELECT metrics_json FROM study_runs WHERE id=?", (run_id,)).fetchone()
            if row:
                merged = json.loads(row[0])
                merged.update(metrics or {})
                db.execute("UPDATE study_runs SET metrics_json=? WHERE id=?",
                           (json.dumps(merged, ensure_ascii=False), run_id))

    def finish(self, run_id, outcome, duration_ms, metrics=None):
        if outcome not in OUTCOMES:
            outcome = "partial"
        with self._lock, closing(self._db()) as db, db:
            row = db.execute("SELECT metrics_json FROM study_runs WHERE id=?", (run_id,)).fetchone()
            if not row:
                return
            merged = json.loads(row[0])
            merged.update(metrics or {})
            db.execute("UPDATE study_runs SET finished_at=?,outcome=?,duration_ms=?,metrics_json=? WHERE id=?",
                       (utc_now(), outcome, max(0, int(duration_ms)),
                        json.dumps(merged, ensure_ascii=False), run_id))

    def run_context(self, run_id):
        with self._lock, closing(self._db()) as db:
            row = db.execute("""SELECT s.id,s.participant,s.task,s.condition,s.cloud,
                                       r.started_at,r.finished_at,r.duration_ms,r.outcome
                                FROM study_runs r JOIN study_sessions s ON r.session_id=s.id
                                WHERE r.id=?""", (run_id,)).fetchone()
        keys = ("session_id","participant","task","condition","cloud",
                "started_at","finished_at","duration_ms","outcome")
        return dict(zip(keys,row)) if row else None

    def begin_manual(self):
        run_id = uuid.uuid4().hex
        if not self.begin(run_id, "Manual", "manual_task"):
            raise ValueError("先に研究セッションを開始してください")
        return run_id

    def finish_manual(self):
        with self._lock, closing(self._db()) as db:
            row = db.execute("SELECT id,started_at FROM study_runs WHERE tool='Manual' "
                             "AND outcome='running' ORDER BY rowid DESC LIMIT 1").fetchone()
        if not row:
            raise ValueError("実行中の手動タスクがありません")
        elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(row[1])).total_seconds()
        self.finish(row[0], "completed", max(0, round(elapsed * 1000)))
        return row[0]

    def rate(self, run_id, rating, achieved):
        if type(rating) is not int or not 1 <= rating <= 5:
            raise ValueError("評価は星1〜5を明示的に選んでください")
        if achieved not in ("achieved", "partial", "not_achieved"):
            raise ValueError("達成度が無効です")
        with self._lock, closing(self._db()) as db, db:
            row = db.execute("SELECT outcome FROM study_runs WHERE id=?", (run_id,)).fetchone()
            if not row or row[0] == "running":
                raise ValueError("完了した研究実行を選んでください")
            db.execute("UPDATE study_runs SET rating=?,achieved=? WHERE id=?", (rating, achieved, run_id))

    def rate_if_present(self, run_id, rating, achieved):
        """Attach an already explicitly submitted product review to a local study."""
        with self._lock, closing(self._db()) as db:
            exists = db.execute("SELECT 1 FROM study_runs WHERE id=?", (run_id,)).fetchone()
        if exists:
            self.rate(run_id, rating, achieved)

    def recent(self, limit=30):
        with self._lock, closing(self._db()) as db:
            rows = db.execute("SELECT id,tool,operation,outcome,rating FROM study_runs "
                              "ORDER BY rowid DESC LIMIT ?", (limit,)).fetchall()
        return [dict(zip(("run_id","tool","operation","outcome","rating"), row)) for row in rows]

    def export_csv(self, path):
        """Export a stable explicit CSV; never export user-generated text or raw scene data."""
        columns = ("session_id","participant","task","condition","run_id","tool","operation",
                   "started_at","finished_at","outcome","duration_ms","rating","achieved","metrics_json")
        with self._lock, closing(self._db()) as db:
            rows = db.execute("""
                SELECT s.id,s.participant,s.task,s.condition,r.id,r.tool,r.operation,
                       r.started_at,r.finished_at,r.outcome,r.duration_ms,r.rating,r.achieved,r.metrics_json
                FROM study_runs r JOIN study_sessions s ON r.session_id=s.id
                ORDER BY r.started_at,r.rowid
            """).fetchall()
        path = Path(path)
        # Do not expose arbitrary CSV formula execution when opened in spreadsheet programs.
        def cell(value):
            if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
                return "'" + value
            return value if value is not None else ""
        with path.open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(columns)
            writer.writerows([cell(v) for v in row] for row in rows)
        return len(rows)
