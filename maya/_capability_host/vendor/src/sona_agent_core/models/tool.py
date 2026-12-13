from __future__ import annotations

from pydantic import Field

from .base import CoreModel
from .context import ExecutionContext
from .error import CoreError
from .source import Freshness, SourceReference


class ToolDefinition(CoreModel):
    name: str
    description: str
    input_schema: dict[str, object]
    output_schema: dict[str, object] | None
    version: str
    risks: tuple[str, ...]
    confirmation_mode: str
    required_capabilities: tuple[str, ...] = ()
    supported_scopes: tuple[str, ...] = ()
    idempotent: bool = False
    timeout_seconds: float | None = None
    metadata: dict[str, object] = Field(default_factory=dict)


class ToolCall(CoreModel):
    tool_call_id: str
    name: str
    arguments: dict[str, object]


class ToolInvocation(CoreModel):
    context: ExecutionContext
    call: ToolCall
    idempotency_key: str
    requested_at: str
    approval_id: str | None = None


class ToolResult(CoreModel):
    tool_call_id: str
    tool_name: str
    status: str
    data: object | None = None
    message: str | None = None
    error: CoreError | None = None
    sources: tuple[SourceReference, ...] = ()
    freshness: Freshness | None = None
    before: object | None = None
    after: object | None = None
    started_at: str | None = None
    completed_at: str | None = None
    metadata: dict[str, object] = Field(default_factory=dict)
