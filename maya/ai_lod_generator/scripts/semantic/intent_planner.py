# -*- coding: utf-8 -*-
"""AI production-intent planning with deterministic fallback."""
from __future__ import annotations

from typing import Any, Dict, Iterable, Optional

from . import presets, prompt_builder, schema

try:
    from ..ai.config import normalize_ai_settings
    from ..ai.lm_studio_client import LMStudioClient, LMStudioError, choose_models
except (ImportError, ValueError):
    from ai.config import normalize_ai_settings  # type: ignore
    from ai.lm_studio_client import LMStudioClient, LMStudioError, choose_models  # type: ignore


def plan_production_intent(
    user_prompt: str,
    preset_name: str,
    source_stats: Dict[str, Any],
    regions: Iterable[Dict[str, Any]],
    ai_settings: Dict[str, Any],
    client: Optional[LMStudioClient] = None,
) -> Dict[str, Any]:
    region_list = list(regions)
    region_ids = [str(item.get("id", "")) for item in region_list if item.get("id")]
    config = normalize_ai_settings(ai_settings)
    fallback = presets.build_fallback_plan(preset_name, user_prompt, region_list)
    result = {
        "mode": "preset_fallback",
        "fallback_used": False,
        "fallback_reason": "",
        "model": "",
        "plan": fallback,
    }
    if config["evaluation_mode"] != "ai_assisted":
        return result

    model_client = client or LMStudioClient(
        config["base_url"],
        timeout_seconds=config["timeout_seconds"],
        api_token=config["api_token"],
    )
    try:
        model = config.get("planner_model") or ""
        if not model:
            chosen = choose_models(model_client.list_models())
            model = chosen["planner_model"]
        if not model:
            raise LMStudioError("Production Intentに使えるテキストモデルが見つかりません。")
        raw = model_client.chat_json(
            model=model,
            messages=prompt_builder.production_intent_messages(
                user_prompt=user_prompt,
                preset_name=preset_name,
                source_stats=source_stats,
                regions=region_list,
            ),
            schema_name="production_intent_plan",
            schema=schema.production_intent_schema(region_ids),
            temperature=config["temperature"],
            max_tokens=2200,
        )
        normalized = schema.validate_production_intent(raw, region_ids)
        normalized["user_prompt"] = str(user_prompt).strip()
        result.update({
            "mode": "ai_assisted",
            "model": model,
            "plan": normalized,
        })
        return result
    except (LMStudioError, ValueError, TypeError, KeyError) as exc:
        result.update({
            "mode": "preset_fallback",
            "fallback_used": True,
            "fallback_reason": str(exc),
            "plan": presets.build_fallback_plan(preset_name, user_prompt, region_list, reason=str(exc)),
        })
        return result
