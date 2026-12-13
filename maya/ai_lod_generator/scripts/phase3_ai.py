# -*- coding: utf-8 -*-
"""Bounded DeepSeek/LLM review for Semantic LOD Phase 3 experiments."""
from __future__ import annotations

import copy
import json
from typing import Any, Dict, Mapping, Optional

from .ai.config import normalize_ai_settings
from .ai.lm_studio_client import LMStudioClient, LMStudioError, choose_models

ACTIONS = (
    "accept",
    "modify_importance",
    "modify_weights",
    "retry_within_limits",
)
CHANNELS = (
    "semantic_importance",
    "silhouette_importance",
    "deformation_importance",
    "texture_importance",
    "gameplay_importance",
)
DECISION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "action": {"type": "string", "enum": list(ACTIONS)},
        "reason": {"type": "string"},
        "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
        "weight_deltas": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                channel: {"type": "number", "minimum": -0.5, "maximum": 0.5}
                for channel in CHANNELS
            },
        },
        "importance_scale": {"type": "number", "minimum": 0.75, "maximum": 1.25},
        "retry_remaining_ratio_delta": {
            "type": "number",
            "minimum": -0.08,
            "maximum": 0.08,
        },
    },
    "required": [
        "action",
        "reason",
        "confidence",
        "weight_deltas",
        "importance_scale",
        "retry_remaining_ratio_delta",
    ],
}


def _clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, float(value)))


def _summary(values):
    data = [float(value) for value in values]
    if not data:
        return {"minimum": 0.0, "maximum": 0.0, "average": 0.0, "nonzero": 0}
    return {
        "minimum": min(data),
        "maximum": max(data),
        "average": sum(data) / float(len(data)),
        "nonzero": sum(1 for value in data if value > 0.0),
    }


def validate_decision(payload: Mapping[str, Any]) -> Dict[str, Any]:
    """Validate an AI decision and clamp every mutable field to safe limits."""
    if not isinstance(payload, Mapping):
        raise ValueError("Phase 3 AI decision must be a JSON object.")
    action = str(payload.get("action", "")).strip()
    if action not in ACTIONS:
        raise ValueError("Unknown Phase 3 action: {0}".format(action))
    raw_deltas = payload.get("weight_deltas") or {}
    if not isinstance(raw_deltas, Mapping):
        raise ValueError("weight_deltas must be an object.")
    deltas = {
        channel: _clamp(raw_deltas.get(channel, 0.0), -0.5, 0.5)
        for channel in CHANNELS
    }
    if action != "modify_weights":
        deltas = {channel: 0.0 for channel in CHANNELS}
    importance_scale = _clamp(payload.get("importance_scale", 1.0), 0.75, 1.25)
    if action != "modify_importance":
        importance_scale = 1.0
    retry_delta = _clamp(payload.get("retry_remaining_ratio_delta", 0.0), -0.08, 0.08)
    if action != "retry_within_limits":
        retry_delta = 0.0
    return {
        "action": action,
        "reason": str(payload.get("reason", "")).strip(),
        "confidence": _clamp(payload.get("confidence", 0.0), 0.0, 1.0),
        "weight_deltas": deltas,
        "importance_scale": importance_scale,
        "retry_remaining_ratio_delta": retry_delta,
    }


def apply_weight_deltas(
    current: Mapping[str, float],
    decision: Mapping[str, Any],
) -> Dict[str, float]:
    """Apply validated deltas while keeping UI-supported weights in 0..5."""
    validated = validate_decision(decision)
    return {
        channel: round(
            _clamp(
                float(current.get(channel, 1.0))
                + validated["weight_deltas"][channel],
                0.0,
                5.0,
            ),
            4,
        )
        for channel in CHANNELS
    }


def _scaled(values, scale):
    return [round(_clamp(float(value) * scale, 0.0, 1.0), 6) for value in values]


def apply_importance_scale(
    semantic_report: Mapping[str, Any],
    decision: Mapping[str, Any],
) -> Dict[str, Any]:
    """Scale Face, Vertex, and Edge importance together so QEM consumes the change."""
    validated = validate_decision(decision)
    result = copy.deepcopy(dict(semantic_report))
    scale = validated["importance_scale"]
    semantic_map = result.setdefault("semantic_map", {})
    channels = semantic_map.setdefault("channels", {})
    summaries = semantic_map.setdefault("channel_summaries", {})
    projections = semantic_map.setdefault("component_projection", {})
    for channel in CHANNELS:
        if channel in channels:
            channels[channel] = _scaled(channels[channel], scale)
            summaries[channel] = _summary(channels[channel])
        projection = projections.get(channel)
        if isinstance(projection, dict):
            if "vertex_values" in projection:
                projection["vertex_values"] = _scaled(projection["vertex_values"], scale)
                projection["vertex_summary"] = _summary(projection["vertex_values"])
            if "edge_values" in projection:
                projection["edge_values"] = _scaled(projection["edge_values"], scale)
                projection["edge_summary"] = _summary(projection["edge_values"])
    result.setdefault("phase3_modifications", []).append({
        "type": "importance_scale",
        "scale": scale,
        "reason": validated["reason"],
    })
    return result


def adjust_remaining_ratios(
    ratios: Mapping[int, float],
    decision: Mapping[str, Any],
) -> Dict[int, float]:
    """Apply a bounded common ratio delta while preserving LOD1 > LOD2 > LOD3."""
    validated = validate_decision(decision)
    delta = validated["retry_remaining_ratio_delta"]
    result = {
        int(level): round(_clamp(float(value) + delta, 0.01, 0.99), 4)
        for level, value in ratios.items()
    }
    ordered = [result[level] for level in (1, 2, 3)]
    if not ordered[0] > ordered[1] > ordered[2]:
        return {int(level): float(value) for level, value in ratios.items()}
    return result


def _messages(
    production_intent: str,
    metrics_summary: Mapping[str, Any],
    current_weights: Mapping[str, float],
    attempt_index: int,
    max_attempts: int,
):
    return [
        {
            "role": "system",
            "content": (
                "You review Semantic LOD experiment results. Return JSON only. "
                "Never request arbitrary code or geometry changes. Choose only an allowed action. "
                "Prefer accept unless measured evidence supports one bounded change."
            ),
        },
        {
            "role": "user",
            "content": json.dumps(
                {
                    "production_intent": production_intent,
                    "metrics_summary": metrics_summary,
                    "current_channel_weights": dict(current_weights),
                    "attempt_index": int(attempt_index),
                    "maximum_attempts": int(max_attempts),
                    "allowed_actions": list(ACTIONS),
                    "limits": {
                        "weight_delta_each": [-0.5, 0.5],
                        "importance_scale": [0.75, 1.25],
                        "remaining_ratio_delta": [-0.08, 0.08],
                    },
                },
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        },
    ]


def _accept(reason: str, fallback_used: bool = False) -> Dict[str, Any]:
    return {
        "action": "accept",
        "reason": reason,
        "confidence": 1.0 if not fallback_used else 0.0,
        "weight_deltas": {channel: 0.0 for channel in CHANNELS},
        "importance_scale": 1.0,
        "retry_remaining_ratio_delta": 0.0,
        "fallback_used": fallback_used,
        "model": "",
    }


def review_experiment(
    production_intent: str,
    metrics_summary: Mapping[str, Any],
    current_weights: Mapping[str, float],
    ai_settings: Mapping[str, Any],
    attempt_index: int,
    max_attempts: int,
    client: Optional[LMStudioClient] = None,
) -> Dict[str, Any]:
    """Return a bounded review; failures deterministically fall back to accept."""
    if int(attempt_index) >= int(max_attempts):
        return _accept("maximum retry count reached")
    settings = dict(ai_settings or {})
    if str(settings.get("evaluation_mode", "rule_based")) != "ai_assisted":
        return _accept("AI review disabled; numerical evaluation completed")
    config = normalize_ai_settings(settings)
    model_client = client or LMStudioClient(
        config["base_url"],
        timeout_seconds=config["timeout_seconds"],
        api_token=config["api_token"],
    )
    try:
        model = config.get("planner_model") or ""
        if not model:
            model = choose_models(model_client.list_models())["planner_model"]
        if not model:
            raise LMStudioError("Phase 3 review model is not available.")
        raw = model_client.chat_json(
            model=model,
            messages=_messages(
                production_intent,
                metrics_summary,
                current_weights,
                attempt_index,
                max_attempts,
            ),
            schema_name="semantic_lod_phase3_decision",
            schema=DECISION_SCHEMA,
            temperature=0.0,
            max_tokens=700,
        )
        result = validate_decision(raw)
        result.update({"fallback_used": False, "model": model})
        return result
    except (LMStudioError, ValueError, TypeError, KeyError) as exc:
        return _accept("AI review fallback: {0}".format(exc), fallback_used=True)
