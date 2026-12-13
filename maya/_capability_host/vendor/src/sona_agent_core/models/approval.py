from __future__ import annotations

from .base import CoreModel
from .context import Actor, ExecutionContext
from .tool import ToolInvocation


class ApprovalRequest(CoreModel):
    approval_id: str
    context: ExecutionContext
    invocation: ToolInvocation
    summary: str
    risk_summary: str | None
    preview: object | None
    required_approver: str | None
    status: str
    created_at: str
    expires_at: str
    decided_at: str | None = None
    consumed_at: str | None = None


class ApprovalDecision(CoreModel):
    approval_id: str
    approver: Actor
    approved: bool
    decided_at: str
    reason: str | None = None
