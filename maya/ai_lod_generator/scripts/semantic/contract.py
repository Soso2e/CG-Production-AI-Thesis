# -*- coding: utf-8 -*-
"""Shared Semantic Region contract (``ai_lod.region_contract`` v1).

One JSON-serialisable document per source mesh. It is the only data exchanged
between the semantic side (segmentation, AI labels, constraints, evaluation)
and the budget/reducer side (budget allocation, reduction). Section ownership:

=================  ===========================  ==============================
section            written by                   read by
=================  ===========================  ==============================
source             semantic (segmentation)      all; staleness check
regions[*] core    semantic (segmentation)      all
regions[*].semantic  semantic (AI / user)        budget, reducer, evaluation
regions[*].constraints  semantic                 budget (hard floors)
face_region        semantic (segmentation)      reducer, evaluation
ai                 semantic                     report/UI only
budget             budget allocator (Antigravity)  reducer, evaluation, report
lods[*].reduction  reducer (Antigravity)        evaluation, report
lods[*].evaluation semantic (evaluation)        budget retry, report, UI
=================  ===========================  ==============================

Rules: never mutate a section you do not own; unknown keys must be preserved;
face indices always refer to the *source* mesh polygon ids at ``source.stamp``.
Pure Python, no Maya import.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

SCHEMA = "ai_lod.region_contract"
VERSION = 1

CHANNELS = (
    "semantic_importance",
    "silhouette_importance",
    "deformation_importance",
    "texture_importance",
    "gameplay_importance",
)

REGION_KINDS = ("geometry_part", "material", "selection_set", "skin_influence", "object", "vision")

# Generic vocabulary; humanoid words are allowed but never required. ``unknown``
# is the mandatory answer when the evidence is insufficient.
CATEGORIES = (
    "head", "face", "neck", "torso", "pelvis", "arm", "hand", "finger", "leg", "foot",
    "tail", "wing", "horn", "ear", "hair", "appendage", "accessory", "clothing", "weapon",
    "body", "panel", "mechanical_part", "wheel", "handle", "detail", "base", "unknown",
)
SIDES = ("left", "right", "center", "none", "unknown")

POLICIES = ("preserve_shape", "preserve_silhouette", "balanced", "reduce_aggressively")
# Suggested minimum remaining ratio per policy. Budget allocation may exceed it;
# it must never go below max(policy floor, constraints.min_triangles).
POLICY_MIN_RATIO = {
    "preserve_shape": 0.45,
    "preserve_silhouette": 0.25,
    "balanced": 0.10,
    "reduce_aggressively": 0.03,
}
LABEL_SOURCES = ("vlm", "llm", "user", "fallback", "metadata")
AI_MODES = ("vlm", "llm", "fallback", "user")
# Below this confidence a label is reported as ``unknown`` to consumers.
MIN_LABEL_CONFIDENCE = 0.5


def clamp01(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number:  # NaN
        return default
    return max(0.0, min(1.0, number))


def topology_stamp(face_vertex_counts: Sequence[int], face_vertex_ids: Sequence[int]) -> str:
    """Stable hash of polygon connectivity (not positions)."""
    digest = hashlib.sha1()
    digest.update(json.dumps([list(map(int, face_vertex_counts)), list(map(int, face_vertex_ids))],
                             separators=(",", ":")).encode("utf-8"))
    return digest.hexdigest()[:16]


def default_semantic(policy: str = "balanced") -> Dict[str, Any]:
    return {
        "label": "unknown",
        "category": "unknown",
        "side": "unknown",
        "confidence": 0.0,
        "label_source": "fallback",
        "importance": {channel: 0.5 for channel in CHANNELS},
        "protection_policy": policy,
        "rationale": "",
    }


def default_constraints() -> Dict[str, Any]:
    return {
        "min_triangles": 0,
        "min_remaining_ratio": 0.0,
        "min_cross_section_segments": 0,
        "lock_boundary": False,
        "reasons": [],
    }


def new_document(source: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "schema": SCHEMA,
        "version": VERSION,
        "source": dict(source),
        "regions": [],
        "face_region": [],
        "ai": {"mode": "fallback", "status": "not_run", "reason": "", "model": ""},
        "budget": None,
        "lods": [],
    }


def effective_category(semantic: Mapping[str, Any]) -> str:
    """Consumers must use this: low-confidence labels never count as known."""
    category = str(semantic.get("category", "unknown"))
    if category not in CATEGORIES:
        return "unknown"
    if semantic.get("label_source") == "user":
        return category
    return category if clamp01(semantic.get("confidence")) >= MIN_LABEL_CONFIDENCE else "unknown"


def policy_floor(region: Mapping[str, Any]) -> int:
    """Hard minimum triangles for budget allocation (policy ratio vs geometric floor)."""
    semantic = region.get("semantic") or {}
    constraints = region.get("constraints") or {}
    triangles = int(region.get("triangle_count", 0) or 0)
    ratio = max(POLICY_MIN_RATIO.get(str(semantic.get("protection_policy")), 0.0),
                clamp01(constraints.get("min_remaining_ratio")))
    return min(triangles, max(int(constraints.get("min_triangles", 0) or 0), int(round(triangles * ratio))))


def region_lookup(document: Mapping[str, Any]) -> Dict[str, Dict[str, Any]]:
    return {str(item["region_id"]): item for item in document.get("regions") or []}


def partition_regions(document: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Regions that form the face partition (each source face in exactly one)."""
    return [item for item in document.get("regions") or [] if item.get("partition")]


def validate(document: Mapping[str, Any]) -> List[str]:
    """Return a list of contract violations (empty means valid)."""
    errors: List[str] = []
    if document.get("schema") != SCHEMA:
        errors.append("schema must be %s" % SCHEMA)
    if int(document.get("version", 0) or 0) != VERSION:
        errors.append("unsupported version")
    source = document.get("source") or {}
    face_count = int(source.get("face_count", -1))
    if face_count < 0:
        errors.append("source.face_count missing")
    seen = set()
    partition_ids = []
    for index, region in enumerate(document.get("regions") or []):
        region_id = str(region.get("region_id", ""))
        if not region_id or region_id in seen:
            errors.append("regions[%d]: missing or duplicate region_id" % index)
        seen.add(region_id)
        if region.get("kind") not in REGION_KINDS:
            errors.append("%s: unknown kind %r" % (region_id, region.get("kind")))
        faces = region.get("face_indices") or []
        if any(not 0 <= int(face) < face_count for face in faces):
            errors.append("%s: face index out of range" % region_id)
        semantic = region.get("semantic") or {}
        if semantic:
            if semantic.get("category") not in CATEGORIES:
                errors.append("%s: unknown category" % region_id)
            if semantic.get("protection_policy") not in POLICIES:
                errors.append("%s: unknown protection_policy" % region_id)
            importance = semantic.get("importance") or {}
            if set(importance) != set(CHANNELS):
                errors.append("%s: importance must contain the five channels" % region_id)
            if not 0.0 <= float(semantic.get("confidence", -1)) <= 1.0:
                errors.append("%s: confidence outside 0..1" % region_id)
        if region.get("partition"):
            partition_ids.append(region_id)
    face_region = document.get("face_region") or []
    if partition_ids:
        if len(face_region) != face_count:
            errors.append("face_region length must equal source.face_count")
        else:
            allowed = set(partition_ids)
            if any(str(item) not in allowed for item in face_region):
                errors.append("face_region references a non-partition region")
            lookup = region_lookup(document)
            for region_id in partition_ids:
                expected = sorted(i for i, value in enumerate(face_region) if value == region_id)
                if sorted(int(f) for f in lookup[region_id].get("face_indices") or []) != expected:
                    errors.append("%s: face_indices disagree with face_region" % region_id)
    budget = document.get("budget")
    if budget is not None:
        lookup = region_lookup(document)
        for level, allocation in (budget.get("per_lod") or {}).items():
            for region_id, values in (allocation.get("regions") or {}).items():
                if region_id not in lookup:
                    errors.append("budget LOD%s: unknown region %s" % (level, region_id))
                    continue
                target = int(values.get("target_triangles", 0))
                if target < policy_floor(lookup[region_id]) and not values.get("floor_waived_reason"):
                    errors.append("budget LOD%s: %s below floor without reason" % (level, region_id))
    return errors


def stale_reason(document: Mapping[str, Any], face_count: int, stamp: str) -> Optional[str]:
    source = document.get("source") or {}
    if int(source.get("face_count", -1)) != int(face_count):
        return "face count changed"
    if source.get("topology_stamp") and stamp and source.get("topology_stamp") != stamp:
        return "topology changed"
    return None


def lod_entry(document: Dict[str, Any], level: int) -> Dict[str, Any]:
    """Get-or-create ``lods[level]`` without touching sections of other owners."""
    for item in document.setdefault("lods", []):
        if int(item.get("level", -1)) == int(level):
            return item
    entry = {"level": int(level), "reduction": None, "evaluation": None}
    document["lods"].append(entry)
    document["lods"].sort(key=lambda item: int(item["level"]))
    return entry


def to_priority_regions(document: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Adapter to the existing production-intent ``priority_regions`` format.

    Lets the current importance-map/reducer path consume semantic labels with no
    reducer change. Unknown low-confidence parts still contribute their
    geometric importance (silhouette for thin protrusions) but no semantic claim.
    """
    output = []
    for region in partition_regions(document):
        semantic = region.get("semantic") or default_semantic()
        importance = {channel: clamp01((semantic.get("importance") or {}).get(channel, 0.5)) for channel in CHANNELS}
        output.append({
            "region_id": region["region_id"],
            "weights": importance,
            "confidence": clamp01(semantic.get("confidence")),
            "reason": "%s (%s): %s" % (effective_category(semantic), semantic.get("label_source", ""),
                                      semantic.get("rationale", ""))[:400],
        })
    return output


def iter_region_faces(document: Mapping[str, Any]) -> Iterable[Any]:
    for region in partition_regions(document):
        yield region["region_id"], region.get("face_indices") or []
