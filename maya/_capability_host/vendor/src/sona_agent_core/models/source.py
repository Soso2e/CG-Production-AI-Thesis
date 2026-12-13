from __future__ import annotations

from pydantic import Field

from .base import CoreModel
from .error import CoreError
from .scope import ScopeRef


class SourceReference(CoreModel):
    provider: str
    resource_type: str
    external_id: str
    title: str | None = None
    uri: str | None = None
    scope: ScopeRef | None = None
    revision: str | None = None
    retrieved_at: str | None = None
    updated_at: str | None = None
    metadata: dict[str, object] = Field(default_factory=dict)


class Freshness(CoreModel):
    status: str
    observed_at: str | None = None
    source_updated_at: str | None = None
    max_age_seconds: int | None = None


class SyncState(CoreModel):
    source_id: str
    scope: ScopeRef
    status: str
    last_attempt_at: str | None = None
    last_success_at: str | None = None
    last_failure_at: str | None = None
    last_error: "CoreError | None" = None
    synced_count: int = 0
    cursor: str | None = None
    revision: str | None = None
    metadata: dict[str, object] = Field(default_factory=dict)
