from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from ..models import ApprovalDecision, ApprovalRequest


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _is_expired(request: ApprovalRequest, now: str | None = None) -> bool:
    return datetime.fromisoformat(request.expires_at.replace("Z", "+00:00")) <= datetime.fromisoformat(
        (now or _now()).replace("Z", "+00:00")
    )


class _ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc, traceback) -> bool:
        try:
            return bool(super().__exit__(exc_type, exc, traceback))
        finally:
            self.close()


class InMemoryApprovalStore:
    def __init__(self) -> None:
        self._requests: dict[str, ApprovalRequest] = {}

    async def create(self, request: ApprovalRequest) -> None:
        if request.approval_id in self._requests:
            raise ValueError("approval already exists")
        self._requests[request.approval_id] = request

    async def get(self, approval_id: str) -> ApprovalRequest | None:
        request = self._requests.get(approval_id)
        if request is not None and request.status == "pending" and _is_expired(request):
            request = request.model_copy(update={"status": "expired", "decided_at": _now()})
            self._requests[approval_id] = request
        return request

    async def decide(self, decision: ApprovalDecision) -> ApprovalRequest:
        request = await self.get(decision.approval_id)
        if request is None:
            raise KeyError(decision.approval_id)
        if request.status != "pending":
            raise ValueError("approval is not pending")
        status = "approved" if decision.approved else "rejected"
        updated = request.model_copy(update={"status": status, "decided_at": decision.decided_at})
        self._requests[decision.approval_id] = updated
        return updated

    async def consume(self, approval_id: str) -> ApprovalRequest:
        request = self._requests[approval_id]
        if request.status != "approved":
            raise ValueError("approval is not approved")
        updated = request.model_copy(update={"status": "consumed", "consumed_at": _now()})
        self._requests[approval_id] = updated
        return updated


class SQLiteApprovalStore:
    """Durable, transaction-safe approval and idempotency state."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30, factory=_ClosingConnection)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS core_approvals (
                    approval_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    decided_at TEXT,
                    consumed_at TEXT,
                    actor TEXT NOT NULL,
                    scope TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    arguments TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    request_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_core_approvals_idempotency
                    ON core_approvals(idempotency_key);
                CREATE TABLE IF NOT EXISTS core_tool_executions (
                    idempotency_key TEXT PRIMARY KEY,
                    fingerprint TEXT NOT NULL,
                    status TEXT NOT NULL,
                    result_json TEXT,
                    started_at TEXT NOT NULL,
                    completed_at TEXT
                );
                """
            )

    @staticmethod
    def _request(row: sqlite3.Row) -> ApprovalRequest:
        data = json.loads(row["request_json"])
        data.update(
            status=row["status"],
            decided_at=row["decided_at"],
            consumed_at=row["consumed_at"],
        )
        return ApprovalRequest.model_validate(data)

    async def create(self, request: ApprovalRequest) -> None:
        with self._connect() as conn:
            try:
                conn.execute(
                    "INSERT INTO core_approvals "
                    "(approval_id,status,created_at,expires_at,decided_at,consumed_at,actor,scope,tool_name,arguments,idempotency_key,request_json) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        request.approval_id,
                        request.status,
                        request.created_at,
                        request.expires_at,
                        request.decided_at,
                        request.consumed_at,
                        request.context.actor.actor_id,
                        request.context.scopes.primary.model_dump_json(),
                        request.invocation.call.name,
                        json.dumps(request.invocation.call.arguments, ensure_ascii=False, sort_keys=True),
                        request.invocation.idempotency_key,
                        request.model_dump_json(),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("approval already exists") from exc

    async def get(self, approval_id: str) -> ApprovalRequest | None:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM core_approvals WHERE approval_id=?", (approval_id,)).fetchone()
            if row is None:
                return None
            request = self._request(row)
            if request.status == "pending" and _is_expired(request):
                decided_at = _now()
                conn.execute(
                    "UPDATE core_approvals SET status='expired', decided_at=? WHERE approval_id=? AND status='pending'",
                    (decided_at, approval_id),
                )
                request = request.model_copy(update={"status": "expired", "decided_at": decided_at})
            return request

    async def decide(self, decision: ApprovalDecision) -> ApprovalRequest:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM core_approvals WHERE approval_id=?", (decision.approval_id,)).fetchone()
            if row is None:
                raise KeyError(decision.approval_id)
            request = self._request(row)
            if request.status == "pending" and _is_expired(request, decision.decided_at):
                conn.execute(
                    "UPDATE core_approvals SET status='expired', decided_at=? WHERE approval_id=?",
                    (decision.decided_at, decision.approval_id),
                )
                raise ValueError("approval is expired")
            if request.status != "pending":
                raise ValueError("approval is not pending")
            status = "approved" if decision.approved else "rejected"
            conn.execute(
                "UPDATE core_approvals SET status=?, decided_at=? WHERE approval_id=? AND status='pending'",
                (status, decision.decided_at, decision.approval_id),
            )
            return request.model_copy(update={"status": status, "decided_at": decision.decided_at})

    async def consume(self, approval_id: str) -> ApprovalRequest:
        consumed_at = _now()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM core_approvals WHERE approval_id=?", (approval_id,)).fetchone()
            if row is None:
                raise KeyError(approval_id)
            request = self._request(row)
            if request.status != "approved":
                raise ValueError("approval is not approved")
            updated = conn.execute(
                "UPDATE core_approvals SET status='consumed', consumed_at=? WHERE approval_id=? AND status='approved'",
                (consumed_at, approval_id),
            )
            if updated.rowcount != 1:
                raise ValueError("approval is not approved")
            return request.model_copy(update={"status": "consumed", "consumed_at": consumed_at})

    async def reserve_execution(self, key: str, fingerprint: str, started_at: str) -> tuple[str, str | None]:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM core_tool_executions WHERE idempotency_key=?", (key,)).fetchone()
            if row is not None:
                if row["fingerprint"] != fingerprint:
                    return "conflict", None
                return str(row["status"]), row["result_json"]
            conn.execute(
                "INSERT INTO core_tool_executions(idempotency_key,fingerprint,status,started_at) VALUES (?,?,'started',?)",
                (key, fingerprint, started_at),
            )
            return "new", None

    async def complete_execution(self, key: str, status: str, result_json: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE core_tool_executions SET status=?, result_json=?, completed_at=? WHERE idempotency_key=?",
                (status, result_json, _now(), key),
            )
