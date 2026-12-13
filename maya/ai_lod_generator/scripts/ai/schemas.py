# -*- coding: utf-8 -*-
"""JSON schemas and strict validation for AI LOD decisions."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List

PRESERVE_KEYS = (
    "border",
    "uv_border",
    "hard_edge",
    "material_border",
    "crease_edge",
    "topology",
)


def planner_schema(candidate_labels: Iterable[str]) -> Dict[str, Any]:
    labels = list(candidate_labels)
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "selected_candidate": {"type": "string", "enum": labels},
            "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
            "reason": {"type": "string"},
            "retry": {"type": "boolean"},
            "retry_remaining_ratios": {
                "type": "array",
                "items": {"type": "number", "minimum": 0.01, "maximum": 0.99},
                "maxItems": 3,
            },
            "preserve_overrides": {
                "type": "object",
                "additionalProperties": False,
                "properties": {key: {"type": "boolean"} for key in PRESERVE_KEYS},
            },
            "risk_flags": {"type": "array", "items": {"type": "string"}, "maxItems": 8},
        },
        "required": [
            "selected_candidate",
            "confidence",
            "reason",
            "retry",
            "retry_remaining_ratios",
            "preserve_overrides",
            "risk_flags",
        ],
    }


VLM_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "best_candidate": {"type": "string"},
        "source_notes": {"type": "string"},
        "reviews": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "candidate": {"type": "string"},
                    "visual_score": {"type": "number", "minimum": 0.0, "maximum": 100.0},
                    "silhouette_score": {"type": "number", "minimum": 0.0, "maximum": 100.0},
                    "artifact_risk": {"type": "number", "minimum": 0.0, "maximum": 100.0},
                    "reason": {"type": "string"},
                },
                "required": [
                    "candidate",
                    "visual_score",
                    "silhouette_score",
                    "artifact_risk",
                    "reason",
                ],
            },
        },
    },
    "required": ["best_candidate", "source_notes", "reviews"],
}


def validate_planner_decision(
    payload: Dict[str, Any],
    candidate_labels: Iterable[str],
    target_ratio: float,
    allow_retry: bool,
) -> Dict[str, Any]:
    labels = list(candidate_labels)
    selected = str(payload.get("selected_candidate", ""))
    if selected not in labels:
        raise ValueError("AIが存在しない候補を選択しました: {0}".format(selected))

    confidence = float(payload.get("confidence", 0.0))
    if not 0.0 <= confidence <= 1.0:
        raise ValueError("AI confidenceが0〜1の範囲外です。")

    retry = bool(payload.get("retry", False)) and bool(allow_retry)
    ratios: List[float] = []
    seen = set()
    for raw in payload.get("retry_remaining_ratios") or []:
        ratio = round(float(raw), 4)
        if not 0.01 <= ratio <= 0.99:
            raise ValueError("AI retry ratioが1〜99%の範囲外です。")
        if abs(ratio - float(target_ratio)) > 0.20:
            raise ValueError("AI retry ratioが目標値から20%以上離れています。")
        if ratio not in seen:
            ratios.append(ratio)
            seen.add(ratio)
    ratios = ratios[:3]
    if retry and not ratios:
        retry = False

    preserve = payload.get("preserve_overrides") or {}
    if not isinstance(preserve, dict):
        raise ValueError("preserve_overridesはobjectである必要があります。")
    invalid = set(preserve) - set(PRESERVE_KEYS)
    if invalid:
        raise ValueError("許可されていない保持設定です: {0}".format(sorted(invalid)))

    return {
        "selected_candidate": selected,
        "confidence": confidence,
        "reason": str(payload.get("reason", "")).strip(),
        "retry": retry,
        "retry_remaining_ratios": ratios,
        "preserve_overrides": {key: bool(value) for key, value in preserve.items()},
        "risk_flags": [str(item) for item in (payload.get("risk_flags") or [])][:8],
    }


def validate_vlm_review(
    payload: Dict[str, Any],
    candidate_labels: Iterable[str],
) -> Dict[str, Any]:
    labels = list(candidate_labels)
    best = str(payload.get("best_candidate", ""))
    if best not in labels:
        raise ValueError("VLMが存在しない候補を選択しました: {0}".format(best))

    reviews = payload.get("reviews") or []
    if not isinstance(reviews, list):
        raise ValueError("VLM reviewsは配列である必要があります。")

    normalized = []
    seen = set()
    for item in reviews:
        if not isinstance(item, dict):
            continue
        label = str(item.get("candidate", ""))
        if label not in labels or label in seen:
            continue
        scores = {}
        for key in ("visual_score", "silhouette_score", "artifact_risk"):
            value = float(item.get(key, 0.0))
            if not 0.0 <= value <= 100.0:
                raise ValueError("VLM scoreが0〜100の範囲外です。")
            scores[key] = value
        normalized.append({
            "candidate": label,
            "visual_score": scores["visual_score"],
            "silhouette_score": scores["silhouette_score"],
            "artifact_risk": scores["artifact_risk"],
            "reason": str(item.get("reason", "")).strip(),
        })
        seen.add(label)

    if not normalized:
        raise ValueError("VLMから有効な候補評価を取得できませんでした。")

    return {
        "best_candidate": best,
        "source_notes": str(payload.get("source_notes", "")).strip(),
        "reviews": normalized,
    }
