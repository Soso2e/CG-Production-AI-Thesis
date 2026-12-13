"""Durable, non-blocking, allowlisted feedback delivery (stdlib only)."""
from __future__ import annotations

import json
import math
import os
import platform
import re
import sqlite3
import ssl
import tempfile
import threading
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from .study import StudyStore

TOOLS = {"AssetChecker", "ai_lod_generator", "MayaAgent"}
OUTCOMES = {"completed", "partial", "error", "cancelled", "blocked", "timeout", "interrupted"}
# Stable fallback categories when a caller reports a terminal failure without an exception.
FAILURE_TYPES = {"error": "UnspecifiedError", "timeout": "Timeout", "blocked": "Blocked",
                 "cancelled": "Cancelled", "interrupted": "Interrupted"}
NUMBER_METRICS = {
    "check_count", "success_count", "warning_count", "finding_count", "error_count",
    "skipped_count", "target_count", "mesh_count", "source_triangles", "output_triangles",
    "target_remaining_ratio", "actual_remaining_ratio", "lod_level", "generation_seconds",
    "quality_score", "chamfer_distance", "hausdorff_distance", "silhouette_difference",
    "normal_difference", "uv_seam_error", "material_boundary_error", "retry_count",
    "tool_calls", "evidence_count", "unchecked_count", "action_count", "approved_count",
    "rejected_count", "adopted_count", "undo_count", "ai_enabled", "vlm_requested",
    "region_count",
    "lost_region_count",
    "worst_region_score",
    "report_saved",
    "clarification_rounds",
    "question_count",
    "answer_count",
    "requirement_revision",
    "requirement_valid_count",
    "requirement_analysis_count",
    "requirement_analysis_seconds",
    "correction_count",
    "claim_count",
    "grounded_claim_count",
    "planned_action_count",
    "tool_event_count",
    "preview_count",
    "apply_count",
    "target_error",
    "triangle_reduction_ratio",
    "bounding_box_deviation",
    "surface_area_deviation",
    "uv_coordinate_deviation",
    "topology_issue_count",
    "global_silhouette_iou",
    "overall_region_score",
    "mean_region_score",
    "important_lost_region_count",
    "normalized_mean_error",
    "normalized_p95_error",
    "coverage",
    "thickness_retention",
    "silhouette_iou",
    "triangle_retention",
    "floor_triangles",
    "floor_violation",
    "lost",
    "region_score",
    "region_importance",
    "region_sample_count",
    "source_index",
    "scenario_index",
    "attempt_index",
    "source_faces",
    "output_faces",
    "source_vertices",
    "output_vertices",
    "quad_ratio",
    "pole_count",
    "skin_deformation_error",
    "popping_error",
    "vlm_quality_score",
    "vlm_acceptable",
    "measurement_count",
    "measurement_omitted_count",
    "scenario_count",
    "attempt_count",
    "seed",
    "sliver_ratio", "degenerate_faces", "duplicate_faces", "non_manifold_edges",
    "triangle_quality_mean", "aspect_ratio_p95",
}
ENUM_METRICS = {
    "mode": {"research", "action", "rule_based", "ai_assisted"},
    "reducer": {"semantic_qem", "maya_poly_reduce", "semantic_quad", "semantic_edge_loop", "other"},
    "risk": {"LOW", "MEDIUM", "HIGH"},
    "vlm_status": {"skipped", "failed", "completed", "success", "reviewed", "unavailable"},
    "verification": {"passed", "failed", "unknown"},
    "validator_kind": {"builtin", "declarative", "python", "mixed"},
    "stage": {"requirements", "generate", "test", "save", "check", "plan", "execute", "verify"},
    "method": {"maya_poly_reduce", "standard_qem", "semantic_qem", "semantic_quad_poly_reduce", "semantic_edge_loop_quad", "quality_retriangulation", "semantic_quad", "semantic_edge_loop", "other"},
    "numeric_status": {"measured", "failed", "skipped", "not_measured", "partial", "unsupported"},
    "requirement_status": {"ready", "needs_clarification", "manual", "unsupported", "error", "idle"},
    "agent_status": {"observed", "success", "failed", "warning", "no_action", "mode_switch_required", "planned", "needs_input", "cancelled", "timeout", "blocked", "partial", "interrupted", "completed"},
    "labelling_mode": {"vlm", "llm", "fallback", "user", "mixed"},
}


TEXT_METRICS = {
    "user_prompt": 4000,
    "requirement_supplement": 4000,
}


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def safe_metrics(values):
    """Filter metrics to the explicit allowlist (numbers, enums, structured items, and prompt text)."""
    result = {}
    for key, value in (values or {}).items():
        if key in {"measurement_count", "measurement_omitted_count"}:
            continue
        if key in {"model_fingerprint", "vision_model_fingerprint"} and isinstance(value, str) and re.fullmatch(r"[0-9a-f]{16}", value):
            result[key] = value
        elif key in TEXT_METRICS and isinstance(value, str):
            trimmed = value.strip()
            if trimmed:
                result[key] = trimmed[:TEXT_METRICS[key]]
        elif key in NUMBER_METRICS and isinstance(value, (int, float)) and math.isfinite(value):
            result[key] = int(value) if isinstance(value, bool) else max(-1e12, min(1e12, value))
        elif key in ENUM_METRICS and isinstance(value, str) and value in ENUM_METRICS[key]:
            result[key] = value
        elif key == "capability_calls" and isinstance(value, list):
            calls = []
            for i, call in enumerate(value[:100], 1):
                if not isinstance(call, dict) or not re.fullmatch(r"[0-9a-f]{16}", str(call.get("fingerprint", ""))):
                    continue
                entry = {"item": "call_%d" % i, "fingerprint": call["fingerprint"]}
                if call.get("capability") in ("scene.selection", "scene.inspect", "scene.transform_channels", "asset.validate", "lod.analyze", "lod.generate"):
                    entry["capability"] = call["capability"]
                calls.append(entry)
            result[key] = calls
        elif key == "checks" and isinstance(value, list):
            checks = []
            for item in value[:200]:
                if not isinstance(item, dict):
                    continue
                check_id = str(item.get("check_id", ""))
                if not re.fullmatch(r"(?:validator_library\.[a-zA-Z0-9_.]{1,100}|custom_[0-9a-f]{16})", check_id):
                    continue
                state = item.get("state")
                if state not in {"SUCCESS", "WARNING", "FAIL", "ERROR", "skipped"}:
                    continue
                entry = dict(check_id=check_id, state=state,
                             duration_ms=max(0, min(1e9, float(item.get("duration_ms", 0)))))
                if type(item.get("detail_count")) is int:
                    entry["detail_count"] = max(0, min(1000000000, item["detail_count"]))
                checks.append(entry)
            result[key] = checks
        elif key == "lods" and isinstance(value, list):
            rows = []
            for item in value:
                if not isinstance(item, dict) or not re.fullmatch(
                        r"(?:s[0-9]{1,4}_a[0-9]{1,3}_)?mesh_[0-9]{1,4}_lod_[123](?:_region_[0-9]{1,4})?",
                        str(item.get("item", ""))):
                    continue
                row = dict(safe_metrics({k:v for k,v in item.items() if k not in {"checks", "lods"}}), item=item["item"])
                rows.append(row)
            result[key] = rows
            result["measurement_count"] = len(rows)
            previous = (values or {}).get("measurement_omitted_count", 0)
            result["measurement_omitted_count"] = len(value) - len(rows) + (
                int(previous) if isinstance(previous, (int, float)) and math.isfinite(previous) else 0)
    return result


def _create_ssl_context() -> ssl.SSLContext:
    """Create a verified SSL context for HTTPS requests in bundled Python.

    Prefers an explicit ``SSL_CERT_FILE`` when set, then ``certifi``'s CA bundle
    (required in Maya's macOS ``mayapy`` where OpenSSL's compiled default CA path
    is absent), then standard system CA bundle files, and finally Python's
    default SSL context.

    Returns:
        ssl.SSLContext: A certificate-verifying SSL context.
    """
    env_cafile = os.environ.get("SSL_CERT_FILE")
    if env_cafile and os.path.isfile(env_cafile):
        return ssl.create_default_context(cafile=env_cafile)
    try:
        import certifi
    except ImportError:
        certifi = None
    if certifi is not None:
        cafile = certifi.where()
        if cafile and os.path.isfile(cafile):
            return ssl.create_default_context(cafile=cafile)
    defaults = ssl.get_default_verify_paths()
    if defaults.cafile or defaults.capath:
        return ssl.create_default_context()
    for candidate in (
        "/etc/ssl/cert.pem",
        "/usr/local/etc/openssl@3/cert.pem",
        "/opt/homebrew/etc/openssl@3/cert.pem",
        "/etc/ssl/certs/ca-certificates.crt",
    ):
        if os.path.isfile(candidate):
            return ssl.create_default_context(cafile=candidate)
    return ssl.create_default_context()


def default_root():
    # Resolved on the calling/UI thread; never call Maya from a sender thread.
    from ..paths import sonatools_data_dir
    return Path(os.environ.get("SONATOOLS_FEEDBACK_DIR", str(sonatools_data_dir() / "feedback")))


class Client:
    def __init__(self, root=None, connection=None, transport=None, clock=time.time):
        self.root = Path(root) if root is not None else default_root()
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "feedback.sqlite3"
        self.clock = clock
        self.transport = transport or self._post
        self._sender_lock = threading.Lock()
        self._thread_lock = threading.Lock()
        self._config_lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self.maya_version = "unknown"
        self.connection = dict(connection or {})
        if connection is None:
            config = Path(__file__).with_name("connection.json")
            if config.exists():
                self.connection = json.loads(config.read_text("utf-8"))
        with closing(self._db()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, tool TEXT, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS manual_epochs (id TEXT PRIMARY KEY, epoch TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS outbox (
                    id TEXT PRIMARY KEY, payload TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                    next_attempt REAL NOT NULL DEFAULT 0, last_error TEXT NOT NULL DEFAULT '');
            """)
        self.study = StudyStore(self.path)

    def _db(self):
        return sqlite3.connect(str(self.path), timeout=5)

    @property
    def enabled(self):
        with closing(self._db()) as db:
            row = db.execute("SELECT value FROM settings WHERE key='consent_v1'").fetchone()
        return bool(row and row[0] == "yes")

    @property
    def configured(self):
        url = urlparse(str(self.connection.get("endpoint", "")))
        return url.scheme == "https" and url.hostname == "script.google.com" and url.path.endswith("/exec")

    def set_enabled(self, enabled):
        # In-flight requests cannot be recalled. Clear every pending record and
        # rotate the consent generation, without waiting for network I/O.
        with self._config_lock, closing(self._db()) as db, db:
            db.execute("INSERT OR REPLACE INTO settings VALUES ('consent_v1',?)", ("yes" if enabled else "no",))
            db.execute("INSERT OR REPLACE INTO settings VALUES ('consent_epoch',?)", (uuid.uuid4().hex,))
            if not enabled:
                db.execute("DELETE FROM outbox")
        if enabled:
            self.start_sender()

    @property
    def consent_epoch(self):
        with closing(self._db()) as db:
            row = db.execute("SELECT value FROM settings WHERE key='consent_epoch'").fetchone()
        return row[0] if row else ""

    def _queue(self, db, payload):
        # Reject on old receivers rather than silently losing expanded measurements.
        event = dict(payload, event_id=uuid.uuid4().hex,
                     schema_version=2 if payload.get("kind") == "run" else 1)
        events = [event]
        rows = event.get("metrics", {}).get("lods", [])
        if event["kind"] == "run" and rows:
            chunks, chunk, size = [], [], 0
            for row in rows:
                n = len(json.dumps(row, ensure_ascii=True)) + 2
                if chunk and (len(chunk) >= 150 or size + n > 30000):
                    chunks.append(chunk)
                    chunk, size = [], 0
                chunk.append(row)
                size += n
            if chunk:
                chunks.append(chunk)
            if len(chunks) > 1:
                event["metrics"] = {k:v for k,v in event["metrics"].items() if k != "lods"}
                event["measurement_set_id"] = event["event_id"]
                event["measurement_batch_count"] = len(chunks)
                for index, values in enumerate(chunks):
                    events.append(dict(kind="measurement_batch", schema_version=2,
                        event_id=uuid.uuid4().hex, run_id=event["run_id"],
                        run_code=event["run_code"], tool=event["tool"], tool_version=event["tool_version"],
                        measurement_set_id=event["measurement_set_id"], batch_index=index,
                        measurement_batch_count=len(chunks), metrics={"lods": values}))
        for queued in events:
            db.execute("INSERT INTO outbox(id,payload) VALUES (?,?)",
                       (queued["event_id"], json.dumps(queued, ensure_ascii=False)))

    def begin(self, tool, version, operation, metrics=None, parent_run_id=""):
        if tool not in TOOLS or not re.fullmatch(r"[a-z_]{1,40}", operation):
            raise ValueError("Unknown tool/operation")
        send_enabled = self.enabled
        study = self.study.active()
        if not send_enabled and not study:
            return None
        run_id = uuid.uuid4().hex
        payload = dict(kind="run", run_id=run_id, run_code=self.code(run_id), tool=tool,
                       tool_version=str(version)[:24], operation=operation,
                       maya_version=self.maya_version, os=platform.system(),
                       started_at=timestamp(), finished_at="", outcome="running", duration_ms=0,
                       parent_run_id=parent_run_id if re.fullmatch(r"[0-9a-f]{32}", parent_run_id or "") else "",
                       error_type="", metrics=safe_metrics(metrics))
        if send_enabled and study and study.get("cloud"):
            payload["study_context"] = {"session_id": study["id"], "participant": study["participant"],
                                        "task": study["task"], "condition": study["condition"]}
        with self._config_lock, closing(self._db()) as db, db:
            if send_enabled and self.enabled:
                db.execute("INSERT INTO runs VALUES (?,?,?)", (run_id, tool, json.dumps(payload)))
                self._queue(db, payload)
            else:
                send_enabled = False
        # Record after committing the feedback transaction: separate SQLite connections
        # must not compete for a write lock on the same database.
        self.study.begin(run_id, tool, operation, safe_metrics(metrics))
        if send_enabled:
            self.start_sender()
        return Run(self, payload, time.monotonic(), self.consent_epoch if send_enabled else None)

    @staticmethod
    def code(run_id):
        short = run_id[:16].upper()
        return "-".join(short[i:i + 4] for i in range(0, 16, 4))

    def recent(self, tool, limit=30):
        with closing(self._db()) as db:
            rows = db.execute("SELECT payload FROM runs WHERE tool=? ORDER BY rowid DESC LIMIT ?", (tool, limit)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def record(self, payload):
        with self._config_lock:
            if not self.enabled:
                return
            with closing(self._db()) as db, db:
                db.execute("INSERT OR REPLACE INTO runs VALUES (?,?,?)", (payload["run_id"], payload["tool"], json.dumps(payload)))
                self._queue(db, payload)
        self.start_sender()

    def update(self, run_id, metrics):
        with closing(self._db()) as db:
            row = db.execute("SELECT payload FROM runs WHERE id=?", (run_id,)).fetchone()
        if row:
            payload = json.loads(row[0])
            payload["metrics"].update(safe_metrics(metrics))
            self.record(payload)

    def feedback(self, run_id, rating, achieved, notes=""):
        if isinstance(rating, bool) or not isinstance(rating, int) or rating not in range(1, 6):
            raise ValueError("星を1〜5で選択してください。")
        if achieved not in {"achieved", "partial", "not_achieved"}:
            raise ValueError("目的を達成できたか選択してください。")
        with self._config_lock:
            if not self.enabled:
                raise ValueError("収集への同意を有効にしてください。")
            with closing(self._db()) as db, db:
                row = db.execute("SELECT payload FROM runs WHERE id=?", (run_id,)).fetchone()
                if not row:
                    raise ValueError("実行記録が見つかりません。")
                run = json.loads(row[0])
                if run["outcome"] == "running":
                    raise ValueError("実行の終了後に評価してください。")
                self._queue(db, dict(kind="feedback", run_id=run_id, run_code=run["run_code"], tool=run["tool"],
                                    rating=rating, achieved=achieved, notes=str(notes).strip()[:4000],
                                    recorded_at=timestamp(), source="maya_ui"))
        self.study.rate_if_present(run_id, rating, achieved)
        self.start_sender()

    def begin_manual(self):
        run_id = self.study.begin_manual()
        context = self.study.run_context(run_id)
        # The task prefix defines which tool the manual comparison belongs to.
        tool = {"CHECK":"AssetChecker", "LOD":"ai_lod_generator",
                "AGENT":"MayaAgent"}.get(context["task"].split("_")[0])
        if not (tool and context["cloud"] and self.enabled):
            return run_id
        with self._config_lock, closing(self._db()) as db, db:
            if not self.enabled:
                return run_id
            payload = dict(kind="run", run_id=run_id, run_code=self.code(run_id), tool=tool,
                           tool_version="manual-v1", operation="manual_task",
                           maya_version=self.maya_version, os=platform.system(),
                           started_at=context["started_at"], finished_at="", duration_ms=0,
                           outcome="running", parent_run_id="", error_type="", metrics={},
                           study_context={k:context[k] for k in ("session_id","participant","task","condition")})
            db.execute("INSERT INTO runs VALUES (?,?,?)", (run_id, tool, json.dumps(payload)))
            db.execute("INSERT INTO manual_epochs VALUES (?,?)", (run_id, self.consent_epoch))
            self._queue(db, payload)
        self.start_sender()
        return run_id

    def finish_manual(self):
        run_id = self.study.finish_manual()
        context = self.study.run_context(run_id)
        with self._config_lock, closing(self._db()) as db, db:
            row = db.execute("SELECT runs.payload,manual_epochs.epoch FROM runs JOIN manual_epochs "
                             "ON runs.id=manual_epochs.id WHERE runs.id=?", (run_id,)).fetchone()
            if row and self.enabled and row[1] == self.consent_epoch:
                payload = json.loads(row[0])
                payload.update(finished_at=context["finished_at"], duration_ms=context["duration_ms"],
                               outcome=context["outcome"])
                db.execute("UPDATE runs SET payload=? WHERE id=?", (json.dumps(payload), run_id))
                self._queue(db, payload)
            db.execute("DELETE FROM manual_epochs WHERE id=?", (run_id,))
        self.start_sender()
        return run_id

    def rate_study(self, run_id, rating, achieved):
        self.study.rate(run_id, rating, achieved)
        with closing(self._db()) as db:
            row = db.execute("SELECT payload FROM runs WHERE id=?", (run_id,)).fetchone()
        if self.enabled and row and json.loads(row[0]).get("study_context"):
            self.feedback(run_id, rating, achieved)
            return True
        return False

    def pending(self):
        with closing(self._db()) as db:
            count, error = db.execute("SELECT COUNT(*), MAX(last_error) FROM outbox").fetchone()
        return count, error or ""

    def flush(self, force=False):
        if not self._sender_lock.acquire(blocking=False):
            return
        try:
            with closing(self._db()) as db:
                rows = db.execute("SELECT id,payload,attempts,next_attempt FROM outbox ORDER BY rowid LIMIT 10").fetchall()
            for event_id, raw, attempts, next_attempt in rows:
                if not force and next_attempt > self.clock():
                    break
                if not self.enabled or not self.configured:
                    return
                # Revocation may have deleted the snapshot since it was read.
                with closing(self._db()) as db:
                    if not db.execute("SELECT 1 FROM outbox WHERE id=?", (event_id,)).fetchone():
                        continue
                try:
                    reply = self.transport(json.loads(raw))
                    if not isinstance(reply, dict) or reply.get("ok") is not True or reply.get("event_id") != event_id:
                        raise ValueError("Invalid receipt")
                    with closing(self._db()) as db, db:
                        db.execute("DELETE FROM outbox WHERE id=?", (event_id,))
                except Exception as exc:
                    # Never persist URLs, server response text, tokens or raw errors.
                    delay = min(3600, 5 * (2 ** min(attempts, 10)))
                    with closing(self._db()) as db, db:
                        db.execute("UPDATE outbox SET attempts=?,next_attempt=?,last_error=? WHERE id=?",
                                   (attempts + 1, self.clock() + delay, type(exc).__name__, event_id))
                    break
        finally:
            self._sender_lock.release()

    def _post(self, payload):
        request = Request(self.connection["endpoint"], json.dumps(payload).encode("utf-8"),
                          {"Content-Type": "application/json"}, method="POST")
        with urlopen(request, timeout=45, context=_create_ssl_context()) as response:
            if response.status != 200:
                raise ValueError("Delivery failed")
            return json.loads(response.read(8192).decode("utf-8"))

    def start_sender(self):
        if not self.configured or not self.enabled:
            return
        with self._thread_lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name="SonaFeedback", daemon=True)
            self._thread.start()

    def _loop(self):
        first = True
        while not self._stop.is_set() and self.enabled:
            self.flush(force=first)
            first = False
            self._stop.wait(5)

    def close(self):
        self._stop.set()

    def form_url(self, run):
        base = str(self.connection.get("feedback_url", ""))
        entries = self.connection.get("feedback_entries", {})
        if urlparse(base).hostname != "docs.google.com":
            return ""
        values = {"run_id": run["run_id"], "run_code": run["run_code"], "tool": run["tool"]}
        args = {"usp": "pp_url"}
        args.update({"entry." + str(entries[key]): value for key, value in values.items() if key in entries})
        return base.split("?")[0] + "?" + urlencode(args)


class Run:
    def __init__(self, client, payload, started, epoch):
        self.client, self.payload, self.started = client, payload, started
        self.epoch = epoch
        self.finished = False

    @property
    def id(self):
        return self.payload["run_id"]

    def update(self, metrics):
        try:
            clean = safe_metrics(metrics)
            self.payload["metrics"].update(clean)
            self.client.study.update_metrics(self.id, clean)
            if self.epoch is not None and self.epoch == self.client.consent_epoch:
                self.client.update(self.id, clean)
        except Exception:
            pass

    def finish(self, outcome="completed", metrics=None, error=None):
        if self.finished:
            return
        self.finished = True
        elapsed = max(0, round((time.monotonic() - self.started) * 1000))
        outcome = outcome if outcome in OUTCOMES else "partial"
        error_type = FAILURE_TYPES.get(outcome, "")
        if error is not None:
            name = type(error).__name__[:64]
            error_type = name if re.fullmatch(r"[a-zA-Z0-9_]+", name) else "Exception"
        self.payload.update(outcome=outcome, finished_at=timestamp(),
                            duration_ms=elapsed, error_type=error_type)
        self.payload["metrics"].update(safe_metrics(metrics))
        study_metrics = dict(self.payload["metrics"])
        if error_type:
            study_metrics["error_type"] = error_type
        self.client.study.finish(self.id, outcome, elapsed, study_metrics)
        if self.epoch is None or self.epoch != self.client.consent_epoch:
            return
        self.client.record(self.payload)


_CLIENT = None


def get_client():
    global _CLIENT
    if _CLIENT is None:
        if os.environ.get("SONATOOLS_FEEDBACK_TEST_MODE") == "1":
            # Test execution must not inherit real consent, study labels, pending
            # events or the production connection, even on a developer's PC.
            root = tempfile.TemporaryDirectory(prefix="sonatools-feedback-test-")
            _CLIENT = Client(root.name, connection={})
            _CLIENT._test_root = root
        else:
            _CLIENT = Client()
    return _CLIENT
