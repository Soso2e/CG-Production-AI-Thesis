"""Evidence-first scene facts and claim provenance."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import time
import uuid
from typing import Any, Iterable, List, Mapping, Optional, Sequence

from .protocol import AgentError, clean


@dataclass(frozen=True)
class Evidence:
    """One observed fact returned by a named Maya capability."""

    id: str
    source: str
    capability: str
    target: str
    data: Any
    request_id: str
    observed_at: float
    duration_ms: int = 0

    def public(self) -> Mapping[str, Any]:
        return {
            "id": self.id,
            "source": self.source,
            "capability": self.capability,
            "target": self.target,
            "data": self.data,
            "request_id": self.request_id,
            "observed_at": self.observed_at,
            "duration_ms": self.duration_ms,
        }


@dataclass(frozen=True)
class Claim:
    """A user-facing statement linked to concrete evidence IDs."""

    text: str
    evidence_ids: Sequence[str] = field(default_factory=tuple)
    confidence: str = "observed"


class EvidenceStore:
    """Bounded in-memory evidence store for one request."""

    def __init__(self, max_items: int = 64, max_item_chars: int = 16000):
        self.max_items = min(max(int(max_items), 1), 256)
        self.max_item_chars = min(max(int(max_item_chars), 1000), 100000)
        self._items = []  # type: List[Evidence]
        self._claims = []  # type: List[Claim]

    @property
    def items(self) -> Sequence[Evidence]:
        return tuple(self._items)

    @property
    def claims(self) -> Sequence[Claim]:
        return tuple(self._claims)

    def add(
        self,
        capability: str,
        data: Any,
        target: str = "scene",
        request_id: str = "",
        duration_ms: int = 0,
        source: str = "maya",
    ) -> Evidence:
        if len(self._items) >= self.max_items:
            raise AgentError("Evidence件数が上限に達しました")
        safe = clean(data)
        encoded = json.dumps(safe, ensure_ascii=False, allow_nan=False)
        if len(encoded) > self.max_item_chars:
            safe = {
                "truncated": True,
                "reason": "evidence item exceeded context limit",
                "preview": encoded[: self.max_item_chars - 200],
            }
        evidence = Evidence(
            id="ev-" + uuid.uuid4().hex[:12],
            source=str(source)[:80],
            capability=str(capability)[:500],
            target=str(target)[:500],
            data=safe,
            request_id=str(request_id)[:160],
            observed_at=time.time(),
            duration_ms=max(0, int(duration_ms)),
        )
        self._items.append(evidence)
        return evidence

    def claim(
        self, text: str, evidence_ids: Iterable[str], confidence: str = "observed"
    ) -> Claim:
        known = {item.id for item in self._items}
        ids = tuple(dict.fromkeys(str(item) for item in evidence_ids))
        if not ids or any(item not in known for item in ids):
            raise AgentError("Claimには存在するEvidenceが必要です")
        if confidence not in ("observed", "inferred", "uncertain"):
            raise AgentError("不明なClaim confidenceです")
        claim = Claim(str(text)[:4000], ids, confidence)
        self._claims.append(claim)
        return claim

    def latest(self, capability: str = "") -> Optional[Evidence]:
        for item in reversed(self._items):
            if not capability or item.capability == capability:
                return item
        return None

    def for_prompt(self, max_chars: int = 50000) -> List[Mapping[str, Any]]:
        """Return newest evidence that fits the LLM context budget."""

        remaining = min(max(int(max_chars), 1000), 200000)
        selected = []
        for item in reversed(self._items):
            public = item.public()
            size = len(json.dumps(public, ensure_ascii=False, allow_nan=False))
            if size > remaining:
                continue
            selected.append(public)
            remaining -= size
        selected.reverse()
        return selected

    def public(self) -> Mapping[str, Any]:
        return {
            "evidence": [item.public() for item in self._items],
            "claims": [
                {
                    "text": claim.text,
                    "evidence_ids": list(claim.evidence_ids),
                    "confidence": claim.confidence,
                }
                for claim in self._claims
            ],
        }
