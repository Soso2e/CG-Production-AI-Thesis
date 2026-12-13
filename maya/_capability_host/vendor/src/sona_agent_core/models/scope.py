from __future__ import annotations

from .base import CoreModel


class ScopeRef(CoreModel):
    type: str
    id: str
    provider: str | None = None
    parent: "ScopeRef | None" = None


class ScopeSet(CoreModel):
    primary: ScopeRef
    additional: tuple[ScopeRef, ...] = ()

