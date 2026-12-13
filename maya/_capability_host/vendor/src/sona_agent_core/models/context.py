from __future__ import annotations

from pydantic import Field

from .base import CoreModel
from .scope import ScopeSet


class Principal(CoreModel):
    principal_id: str
    principal_type: str
    provider: str
    roles: tuple[str, ...] = ()
    capabilities: tuple[str, ...] = ()
    verified_at: str | None = None
    attributes: dict[str, object] = Field(default_factory=dict)


class Actor(CoreModel):
    actor_id: str
    actor_type: str
    display_name: str | None = None
    principal: Principal


class Client(CoreModel):
    client_id: str
    name: str
    version: str | None = None
    instance_id: str | None = None


class ExecutionContext(CoreModel):
    request_id: str
    execution_id: str
    actor: Actor
    client: Client
    scopes: ScopeSet
    channel: str
    locale: str = "ja-JP"
    timezone: str = "Asia/Tokyo"
    session_id: str | None = None
    correlation_id: str | None = None
    started_at: str | None = None
    metadata: dict[str, object] = Field(default_factory=dict)
