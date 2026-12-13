# -*- coding: utf-8 -*-
"""LOD generation plan construction."""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, List

try:
    from .ai import config as ai_config
except (ImportError, ValueError):
    from ai import config as ai_config  # type: ignore

DEFAULT_REMAINING_RATIOS = {1: 0.50, 2: 0.25, 3: 0.10}
DEFAULT_CANDIDATE_SPREAD = 0.08


def requested_levels(settings):
    values = tuple(sorted({int(v) for v in settings.get('lod_levels', (1, 2, 3))}))
    if not values or any(v not in (1, 2, 3) for v in values):
        raise ValueError('再生成するLODを1〜3から選択してください。')
    return values


def _clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


def normalize_settings(settings: Dict[str, Any]) -> Dict[str, Any]:
    ratios = settings.get("remaining_ratios") or DEFAULT_REMAINING_RATIOS
    normalized = {
        int(level): float(ratio)
        for level, ratio in ratios.items()
        if int(level) in (1, 2, 3)
    }
    if set(normalized) != {1, 2, 3}:
        raise ValueError("LOD1〜LOD3の残存率をすべて指定してください。")

    for level, ratio in normalized.items():
        if not 0.01 <= ratio <= 0.99:
            raise ValueError("LOD{0}の残存率は1〜99%で指定してください。".format(level))

    if not (normalized[1] > normalized[2] > normalized[3]):
        raise ValueError("残存率は LOD1 > LOD2 > LOD3 の順にしてください。")

    spread = float(settings.get("candidate_spread", DEFAULT_CANDIDATE_SPREAD))
    if not 0.0 <= spread <= 0.30:
        raise ValueError("候補幅は0〜30%で指定してください。")

    preserve = dict(settings.get("preserve") or {})
    preserve_defaults = {
        "border": True,
        "uv_border": True,
        "hard_edge": True,
        "material_border": True,
        "crease_edge": True,
        "topology": True,
    }
    preserve_defaults.update({key: bool(value) for key, value in preserve.items()})

    ai_settings = dict(settings.get("ai") or {})
    if "evaluation_mode" in settings:
        ai_settings.setdefault("evaluation_mode", settings["evaluation_mode"])

    return {
        "remaining_ratios": normalized,
        "candidate_spread": spread,
        "preserve": preserve_defaults,
        "ai": ai_config.normalize_ai_settings(ai_settings),
    }


def candidate_ratios(target: float, spread: float) -> List[Dict[str, Any]]:
    """Return conservative, target, and aggressive remaining-ratio candidates."""
    candidates = [
        ("conservative", _clamp(target + spread, 0.01, 0.99)),
        ("target", _clamp(target, 0.01, 0.99)),
        ("aggressive", _clamp(target - spread, 0.01, 0.99)),
    ]
    unique: List[Dict[str, Any]] = []
    seen = set()
    for label, ratio in candidates:
        rounded = round(ratio, 4)
        if rounded in seen:
            continue
        unique.append({"label": label, "remaining_ratio": rounded})
        seen.add(rounded)
    return unique


def build_plan(settings: Dict[str, Any]) -> Dict[str, Any]:
    normalized = normalize_settings(settings)
    levels = []
    for level in requested_levels(settings):
        target = normalized["remaining_ratios"][level]
        levels.append({
            "level": level,
            "target_remaining_ratio": target,
            "candidates": candidate_ratios(target, normalized["candidate_spread"]),
        })
    return {
        "levels": levels,
        "preserve": normalized["preserve"],
        "candidate_spread": normalized["candidate_spread"],
        "ai": normalized["ai"],
    }


def public_plan(plan: Dict[str, Any]) -> Dict[str, Any]:
    """Return a report-safe plan with API credentials removed."""
    result = deepcopy(plan)
    if "ai" in result:
        result["ai"].pop("api_token", None)
    return result
