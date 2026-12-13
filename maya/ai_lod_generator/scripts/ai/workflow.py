# -*- coding: utf-8 -*-
"""Maya-facing AI selection orchestration with optional viewport review."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from . import selector


def select_for_level(
    source: str,
    source_stats: Dict[str, Any],
    level_plan: Dict[str, Any],
    candidates: List[Dict[str, Any]],
    ai_settings: Dict[str, Any],
    previous_attempts: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    previews: Dict[str, str] = {}
    preview_error = ""
    if ai_settings.get("evaluation_mode") == "ai_assisted" and ai_settings.get("use_vlm"):
        try:
            from .. import viewport_capture
            previews = viewport_capture.capture_previews(source, candidates)
        except Exception as exc:  # Maya viewport failures must not stop LOD generation.
            preview_error = str(exc)

    try:
        result = selector.select_candidate(
            source_stats=source_stats,
            level=int(level_plan["level"]),
            target_ratio=float(level_plan["target_remaining_ratio"]),
            candidates=candidates,
            ai_settings=ai_settings,
            preview_paths=previews or None,
            previous_attempts=previous_attempts or [],
            allow_retry=bool(ai_settings.get("max_retry_rounds", 0)),
        )
        if preview_error:
            result["preview_error"] = preview_error
        result["preview_count"] = len(previews)
        return result
    finally:
        if previews and not ai_settings.get("keep_previews"):
            from .. import viewport_capture
            viewport_capture.cleanup_previews(previews)
