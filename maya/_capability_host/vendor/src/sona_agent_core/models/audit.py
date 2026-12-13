from __future__ import annotations

from pydantic import Field

from .base import CoreModel
from .context import Actor, Client, ExecutionContext
from .error import CoreError
from .scope import ScopeRef
from .source import SourceReference


class AuditEvent(CoreModel):
    event_id: str
    event_type: str
    occurred_at: str
    context: ExecutionContext
    actor: Actor
    client: Client
    scope: ScopeRef
    action: str | None = None
    target: SourceReference | None = None
    tool_name: str | None = None
    tool_call_id: str | None = None
    approval_id: str | None = None
    status: str | None = None
    before: object | None = None
    after: object | None = None
    error: CoreError | None = None
    metadata: dict[str, object] = Field(default_factory=dict)
