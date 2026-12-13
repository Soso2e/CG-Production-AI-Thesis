# -*- coding: utf-8 -*-
"""Schema and validation for production-intent planning."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List

from .presets import CHANNELS


def production_intent_schema(region_ids: Iterable[str]) -> Dict[str, Any]:
    allowed = sorted(set(str(item) for item in region_ids if str(item)))
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "asset_type": {"type": "string"},
            "camera_context": {"type": "string"},
            "gameplay_context": {"type": "string"},
            "global_weights": {
                "type": "object",
                "additionalProperties": False,
                "properties": {key: {"type": "number", "minimum": 0.0, "maximum": 1.0} for key in CHANNELS},
                "required": list(CHANNELS),
            },
            "priority_regions": {
                "type": "array",
                "maxItems": 64,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "region_id": {"type": "string", "enum": allowed},
                        "weights": {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {key: {"type": "number", "minimum": 0.0, "maximum": 1.0} for key in CHANNELS},
                            "required": list(CHANNELS),
                        },
                        "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                        "reason": {"type": "string"},
                    },
                    "required": ["region_id", "weights", "confidence", "reason"],
                },
            },
            "maximum_loss_tolerance": {"type": "number", "minimum": 0.0, "maximum": 1.0},
            "required_test_poses": {"type": "array", "items": {"type": "string"}, "maxItems": 16},
            "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
            "reasoning": {"type": "string"},
            "unresolved_region_ids": {
                "type": "array",
                "items": {"type": "string", "enum": allowed},
                "maxItems": 64,
            },
        },
        "required": [
            "asset_type", "camera_context", "gameplay_context", "global_weights",
            "priority_regions", "maximum_loss_tolerance", "required_test_poses",
            "confidence", "reasoning", "unresolved_region_ids",
        ],
    }


def _weight_map(value: Any, field: str) -> Dict[str, float]:
    if not isinstance(value, dict):
        raise ValueError("{0} must be an object".format(field))
    if set(value) != set(CHANNELS):
        raise ValueError("{0} must contain exactly the semantic channels".format(field))
    output = {}
    for channel in CHANNELS:
        number = float(value[channel])
        if not 0.0 <= number <= 1.0:
            raise ValueError("{0}.{1} must be between 0 and 1".format(field, channel))
        output[channel] = number
    return output


def validate_production_intent(payload: Dict[str, Any], region_ids: Iterable[str]) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("production intent must be an object")
    allowed = set(str(item) for item in region_ids if str(item))
    priority = []
    seen = set()
    for item in payload.get("priority_regions") or []:
        if not isinstance(item, dict):
            raise ValueError("priority_regions entries must be objects")
        region_id = str(item.get("region_id", ""))
        if region_id not in allowed:
            raise ValueError("Unknown region_id: {0}".format(region_id))
        if region_id in seen:
            continue
        confidence = float(item.get("confidence", 0.0))
        if not 0.0 <= confidence <= 1.0:
            raise ValueError("priority region confidence must be between 0 and 1")
        priority.append({
            "region_id": region_id,
            "weights": _weight_map(item.get("weights"), "priority_regions.weights"),
            "confidence": confidence,
            "reason": str(item.get("reason", "")).strip(),
        })
        seen.add(region_id)

    tolerance = float(payload.get("maximum_loss_tolerance", 0.0))
    confidence = float(payload.get("confidence", 0.0))
    if not 0.0 <= tolerance <= 1.0:
        raise ValueError("maximum_loss_tolerance must be between 0 and 1")
    if not 0.0 <= confidence <= 1.0:
        raise ValueError("confidence must be between 0 and 1")

    unresolved: List[str] = []
    for value in payload.get("unresolved_region_ids") or []:
        region_id = str(value)
        if region_id not in allowed:
            raise ValueError("Unknown unresolved region_id: {0}".format(region_id))
        if region_id not in unresolved:
            unresolved.append(region_id)

    return {
        "asset_type": str(payload.get("asset_type", "unknown")).strip() or "unknown",
        "camera_context": str(payload.get("camera_context", "")).strip(),
        "gameplay_context": str(payload.get("gameplay_context", "")).strip(),
        "global_weights": _weight_map(payload.get("global_weights"), "global_weights"),
        "priority_regions": priority,
        "maximum_loss_tolerance": tolerance,
        "required_test_poses": [str(item).strip() for item in (payload.get("required_test_poses") or []) if str(item).strip()][:16],
        "confidence": confidence,
        "reasoning": str(payload.get("reasoning", "")).strip(),
        "unresolved_region_ids": unresolved,
    }
