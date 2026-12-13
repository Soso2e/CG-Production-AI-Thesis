# -*- coding: utf-8 -*-
"""Production intent presets and deterministic fallback planning."""
from __future__ import annotations

import re
from copy import deepcopy
from typing import Any, Dict, Iterable, List, Tuple

CHANNELS = (
    "semantic_importance",
    "silhouette_importance",
    "deformation_importance",
    "texture_importance",
    "gameplay_importance",
)

PRESETS: Dict[str, Dict[str, Any]] = {
    "third_person_character": {
        "label": "Third Person Character",
        "asset_type": "character",
        "camera_context": "third_person_gameplay",
        "gameplay_context": "full_body_action",
        "prompt": "三人称アクション用。全身シルエット、武器、手足、肩・肘・膝・股関節の変形を優先する。",
        "global_weights": {
            "semantic_importance": 0.70,
            "silhouette_importance": 0.90,
            "deformation_importance": 0.90,
            "texture_importance": 0.45,
            "gameplay_importance": 0.85,
        },
        "keywords": {
            "face": (0.78, 0.70, 0.55, 0.75, 0.55),
            "head": (0.78, 0.75, 0.55, 0.70, 0.60),
            "weapon": (0.95, 1.00, 0.45, 0.65, 1.00),
            "hand": (0.82, 0.78, 0.82, 0.55, 0.82),
            "arm": (0.72, 0.72, 0.90, 0.40, 0.75),
            "leg": (0.72, 0.78, 0.92, 0.40, 0.80),
            "joint": (0.75, 0.65, 1.00, 0.35, 0.75),
        },
        "required_test_poses": ["elbow_90", "knee_90", "shoulder_raise", "hip_flex"],
        "maximum_loss_tolerance": 0.25,
    },
    "dialogue_character": {
        "label": "Dialogue Character",
        "asset_type": "character",
        "camera_context": "close_up_dialogue",
        "gameplay_context": "facial_performance",
        "prompt": "会話シーン用。顔、目、口、眉、髪の輪郭、表情変形を最優先する。胴体背面は削減を許容する。",
        "global_weights": {
            "semantic_importance": 0.90,
            "silhouette_importance": 0.72,
            "deformation_importance": 0.95,
            "texture_importance": 0.82,
            "gameplay_importance": 0.62,
        },
        "keywords": {
            "face": (1.00, 0.90, 1.00, 1.00, 0.85),
            "head": (0.95, 0.92, 0.90, 0.92, 0.80),
            "eye": (1.00, 0.95, 1.00, 1.00, 0.88),
            "mouth": (1.00, 0.90, 1.00, 0.98, 0.88),
            "lip": (1.00, 0.90, 1.00, 0.98, 0.88),
            "brow": (0.95, 0.82, 0.95, 0.92, 0.80),
            "hair": (0.82, 0.95, 0.45, 0.85, 0.62),
        },
        "required_test_poses": ["mouth_open", "blink", "brow_raise", "smile"],
        "maximum_loss_tolerance": 0.12,
    },
    "first_person_weapon": {
        "label": "First Person Weapon",
        "asset_type": "weapon",
        "camera_context": "first_person_close",
        "gameplay_context": "aiming_and_firing",
        "prompt": "一人称武器用。照準、銃口、手元、主要外周、可動部を最優先する。画面外側や底面は削減を許容する。",
        "global_weights": {
            "semantic_importance": 0.85,
            "silhouette_importance": 1.00,
            "deformation_importance": 0.62,
            "texture_importance": 0.78,
            "gameplay_importance": 1.00,
        },
        "keywords": {
            "sight": (1.00, 1.00, 0.60, 0.92, 1.00),
            "scope": (1.00, 1.00, 0.55, 0.92, 1.00),
            "muzzle": (0.95, 1.00, 0.50, 0.82, 0.95),
            "trigger": (0.92, 0.88, 0.90, 0.78, 1.00),
            "grip": (0.88, 0.90, 0.80, 0.70, 0.92),
            "hand": (0.90, 0.88, 0.90, 0.82, 0.92),
        },
        "required_test_poses": ["idle", "aim", "reload"],
        "maximum_loss_tolerance": 0.15,
    },
    "crowd_character": {
        "label": "Crowd Character",
        "asset_type": "character",
        "camera_context": "mid_to_far_crowd",
        "gameplay_context": "background_animation",
        "prompt": "群衆キャラクター用。全身シルエットと主要関節の安定性を残し、顔や細かな装飾は大幅に削減する。",
        "global_weights": {
            "semantic_importance": 0.45,
            "silhouette_importance": 0.88,
            "deformation_importance": 0.78,
            "texture_importance": 0.30,
            "gameplay_importance": 0.48,
        },
        "keywords": {
            "head": (0.58, 0.82, 0.50, 0.35, 0.45),
            "arm": (0.50, 0.72, 0.85, 0.25, 0.48),
            "leg": (0.52, 0.80, 0.88, 0.25, 0.52),
            "joint": (0.52, 0.68, 0.92, 0.20, 0.50),
        },
        "required_test_poses": ["walk", "run", "turn"],
        "maximum_loss_tolerance": 0.38,
    },
    "mobile_environment": {
        "label": "Mobile Environment",
        "asset_type": "environment",
        "camera_context": "mobile_mid_to_far",
        "gameplay_context": "static_environment",
        "prompt": "モバイル遠景環境用。主要シルエット、建物外周、通路やランドマークを残し、背面・底面・細部を優先的に削減する。",
        "global_weights": {
            "semantic_importance": 0.48,
            "silhouette_importance": 0.95,
            "deformation_importance": 0.05,
            "texture_importance": 0.42,
            "gameplay_importance": 0.75,
        },
        "keywords": {
            "roof": (0.72, 0.95, 0.05, 0.45, 0.70),
            "outline": (0.78, 1.00, 0.05, 0.35, 0.78),
            "door": (0.72, 0.82, 0.05, 0.55, 0.82),
            "path": (0.78, 0.75, 0.05, 0.45, 0.95),
            "landmark": (0.95, 1.00, 0.05, 0.75, 1.00),
        },
        "required_test_poses": [],
        "maximum_loss_tolerance": 0.42,
    },
    "custom": {
        "label": "Custom",
        "asset_type": "unknown",
        "camera_context": "custom",
        "gameplay_context": "custom",
        "prompt": "用途、カメラ距離、優先したい部位、許容できる品質低下を具体的に記述する。",
        "global_weights": {channel: 0.50 for channel in CHANNELS},
        "keywords": {},
        "required_test_poses": [],
        "maximum_loss_tolerance": 0.30,
    },
}


def preset_items() -> List[Tuple[str, str]]:
    return [(key, str(value["label"])) for key, value in PRESETS.items()]


def get_preset(name: str) -> Dict[str, Any]:
    return deepcopy(PRESETS.get(name) or PRESETS["custom"])


def _normalized_text(value: str) -> str:
    return re.sub(r"[^0-9a-z]+", " ", value.lower()).strip()


def _match_scores(label: str, keyword_map: Dict[str, Tuple[float, ...]]) -> Dict[str, float]:
    text = _normalized_text(label)
    values = [0.0] * len(CHANNELS)
    for keyword, weights in keyword_map.items():
        if keyword in text:
            values = [max(current, float(weight)) for current, weight in zip(values, weights)]
    return dict(zip(CHANNELS, values))


def build_fallback_plan(
    preset_name: str,
    user_prompt: str,
    regions: Iterable[Dict[str, Any]],
    reason: str = "",
) -> Dict[str, Any]:
    preset = get_preset(preset_name)
    priority_regions = []
    unresolved = []
    for region in regions:
        region_id = str(region.get("id", ""))
        label = "{0} {1}".format(region.get("label", ""), region_id)
        scores = _match_scores(label, preset.get("keywords") or {})
        if max(scores.values() or [0.0]) <= 0.0:
            if not region.get("face_indices"):
                unresolved.append(region_id)
            continue
        priority_regions.append({
            "region_id": region_id,
            "weights": scores,
            "confidence": 0.55,
            "reason": "preset keyword match",
        })

    return {
        "asset_type": preset["asset_type"],
        "camera_context": preset["camera_context"],
        "gameplay_context": preset["gameplay_context"],
        "user_prompt": str(user_prompt or preset["prompt"]).strip(),
        "global_weights": deepcopy(preset["global_weights"]),
        "priority_regions": priority_regions,
        "maximum_loss_tolerance": float(preset["maximum_loss_tolerance"]),
        "required_test_poses": list(preset["required_test_poses"]),
        "confidence": 0.45 if reason else 0.60,
        "reasoning": reason or "deterministic preset fallback",
        "unresolved_region_ids": sorted(set(unresolved)),
    }
