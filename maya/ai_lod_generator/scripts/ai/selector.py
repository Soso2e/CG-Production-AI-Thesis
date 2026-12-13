# -*- coding: utf-8 -*-
"""Hybrid rule + VLM + LLM candidate selection with safe fallback."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

try:
    from .. import evaluator
except (ImportError, ValueError):
    import evaluator  # type: ignore

from . import prompt_builder, schemas
from .config import normalize_ai_settings
from .lm_studio_client import LMStudioClient, LMStudioError, choose_models


def _valid_candidates(candidates: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [
        item for item in candidates
        if item.get("status") == "ok" and item.get("metrics") and item.get("label")
    ]


def select_candidate(
    source_stats: Dict[str, Any],
    level: int,
    target_ratio: float,
    candidates: Iterable[Dict[str, Any]],
    ai_settings: Dict[str, Any],
    preview_paths: Optional[Dict[str, str]] = None,
    previous_attempts: Optional[List[Dict[str, Any]]] = None,
    allow_retry: bool = True,
    client: Optional[LMStudioClient] = None,
) -> Dict[str, Any]:
    """Select a candidate using AI when available, otherwise return rule fallback."""
    valid = _valid_candidates(candidates)
    if not valid:
        raise ValueError("評価可能なLOD候補がありません。")

    rule_choice = evaluator.select_best(valid)
    result: Dict[str, Any] = {
        "selected_candidate": str(rule_choice["label"]),
        "mode": "rule_based",
        "fallback_used": False,
        "fallback_reason": "",
        "rule_based_candidate": str(rule_choice["label"]),
        "planner_model": "",
        "vision_model": "",
        "visual_review": None,
        "decision": None,
        "retry": False,
        "retry_remaining_ratios": [],
        "preserve_overrides": {},
    }

    config = normalize_ai_settings(ai_settings)
    if config["evaluation_mode"] != "ai_assisted":
        return result

    model_client = client or LMStudioClient(
        config["base_url"],
        timeout_seconds=config["timeout_seconds"],
        api_token=config["api_token"],
    )

    try:
        models = model_client.list_models()
        chosen = choose_models(
            models,
            planner_model=config["planner_model"],
            vision_model=config["vision_model"],
        )
        planner_model = chosen["planner_model"]
        vision_model = chosen["vision_model"]
        if not planner_model:
            raise LMStudioError("テキスト判断に使えるモデルが見つかりません。")

        result["planner_model"] = planner_model
        result["vision_model"] = vision_model
        visual_review = None
        labels = [str(item["label"]) for item in valid]

        if config["use_vlm"] and vision_model and preview_paths:
            try:
                visual_raw = model_client.chat_json(
                    model=vision_model,
                    messages=prompt_builder.vlm_messages(
                        source_stats,
                        level,
                        target_ratio,
                        valid,
                        preview_paths,
                    ),
                    schema_name="lod_visual_review",
                    schema=schemas.VLM_SCHEMA,
                    temperature=0.0,
                    max_tokens=1400,
                )
                visual_review = schemas.validate_vlm_review(visual_raw, labels)
                result["visual_review"] = visual_review
            except (LMStudioError, ValueError, TypeError, KeyError) as visual_exc:
                result["visual_error"] = str(visual_exc)

        decision_raw = model_client.chat_json(
            model=planner_model,
            messages=prompt_builder.planner_messages(
                source_stats,
                level,
                target_ratio,
                valid,
                str(rule_choice["label"]),
                visual_review=visual_review,
                previous_attempts=previous_attempts,
            ),
            schema_name="lod_selection_decision",
            schema=schemas.planner_schema(labels),
            temperature=config["temperature"],
            max_tokens=1200,
        )
        decision = schemas.validate_planner_decision(
            decision_raw,
            labels,
            target_ratio,
            allow_retry=allow_retry,
        )
        result.update({
            "selected_candidate": decision["selected_candidate"],
            "mode": "ai_assisted",
            "decision": decision,
            "retry": decision["retry"],
            "retry_remaining_ratios": decision["retry_remaining_ratios"],
            "preserve_overrides": decision["preserve_overrides"],
        })
        return result
    except (LMStudioError, ValueError, TypeError, KeyError) as exc:
        result.update({
            "mode": "rule_based_fallback",
            "fallback_used": True,
            "fallback_reason": str(exc),
        })
        return result
