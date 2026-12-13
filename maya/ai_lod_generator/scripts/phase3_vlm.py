# -*- coding: utf-8 -*-
"""Optional structured vision-model review for Phase 3 preview pairs."""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional
import math

from .ai.config import normalize_ai_settings
from .ai.lm_studio_client import LMStudioClient, choose_models, image_data_url

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "acceptable": {"type": "boolean"},
        "quality_score": {"type": "number", "minimum": 0.0, "maximum": 1.0},
        "issues": {"type": "array", "items": {"type": "string"}, "maxItems": 8},
        "reason": {"type": "string"},
    },
    "required": ["acceptable", "quality_score", "issues", "reason"],
}


def review_candidate(
    production_intent: str,
    method: str,
    lod_level: int,
    visual_evaluation: Mapping[str, Any],
    ai_settings: Mapping[str, Any],
    client: Optional[LMStudioClient] = None,
) -> Dict[str, Any]:
    settings = dict(ai_settings or {})
    if settings.get("evaluation_mode") != "ai_assisted" or not bool(settings.get("use_vlm", False)):
        return {"status": "skipped", "reason": "Vision review is disabled."}
    preview_paths = visual_evaluation.get("preview_paths") or {}
    if not preview_paths:
        return {"status": "skipped", "reason": "Preview pairs are unavailable."}
    valid_views = [view for view in ('current','front','side','top')
                   if (preview_paths.get(view) or {}).get('source')
                   and (preview_paths.get(view) or {}).get('candidate')]
    if not valid_views:
        return {"status": "skipped", "reason": "Source/candidate image pairs are incomplete."}
    model = ''
    config = {}
    try:
        config = normalize_ai_settings(settings)
        model_client = client or LMStudioClient(
            config["base_url"], timeout_seconds=config["timeout_seconds"], api_token=config["api_token"],
        )
        model = config.get("vision_model") or ""
        if not model:
            model = choose_models(model_client.list_models())["vision_model"]
        if not model:
            return {"status": "skipped", "reason": "Vision model is unavailable."}
        content = [{
            "type": "text",
            "text": "Compare source then candidate for this intent: {0}. Method={1}, LOD={2}.".format(
                production_intent, method, lod_level
            ),
        }]
        for view in ("current", "front", "side", "top"):
            pair = preview_paths.get(view) or {}
            if pair.get("source") and pair.get("candidate"):
                content.extend([
                    {"type": "text", "text": view + " source"},
                    {"type": "image_url", "image_url": {"url": image_data_url(pair["source"])}},
                    {"type": "text", "text": view + " candidate"},
                    {"type": "image_url", "image_url": {"url": image_data_url(pair["candidate"])}},
                ])
        raw = model_client.chat_json(
            model=model,
            messages=[
                {"role": "system", "content": "Return only the requested JSON visual comparison."},
                {"role": "user", "content": content},
            ],
            schema_name="phase3_visual_review",
            schema=SCHEMA,
            temperature=0.0,
            max_tokens=500,
        )
        if not isinstance(raw, dict) or type(raw.get('acceptable')) is not bool:
            raise ValueError('Vision response acceptable must be a boolean.')
        score = raw.get('quality_score')
        if type(score) not in (int,float) or not math.isfinite(score) or not 0 <= score <= 1:
            raise ValueError('Vision response quality_score must be a finite 0..1 number.')
        if not isinstance(raw.get('issues'),list) or any(not isinstance(v,str) for v in raw['issues']):
            raise ValueError('Vision response issues must be a list of strings.')
        if not isinstance(raw.get('reason'),str): raise ValueError('Vision response reason must be a string.')
        return {
            "status": "pass",
            "model": model,
            "acceptable": bool(raw.get("acceptable", False)),
            "quality_score": max(0.0, min(1.0, float(raw.get("quality_score", 0.0)))),
            "issues": [str(item) for item in (raw.get("issues") or [])[:8]],
            "reason": str(raw.get("reason", "")),
        }
    except Exception as exc:
        reason=str(exc)
        secret=str(config.get('api_token') or settings.get('api_token') or '')
        if secret: reason=reason.replace(secret,'[redacted]')
        return {"status": "failed", "reason": reason, "model": model}
