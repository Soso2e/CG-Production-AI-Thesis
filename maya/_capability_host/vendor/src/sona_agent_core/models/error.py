from __future__ import annotations

from pydantic import Field

from .base import CoreModel


class CoreError(CoreModel):
    code: str
    message: str
    category: str
    retryable: bool = False
    source: str | None = None
    details: dict[str, object] = Field(default_factory=dict)
