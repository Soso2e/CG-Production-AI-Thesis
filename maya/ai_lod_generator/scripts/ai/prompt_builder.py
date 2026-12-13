# -*- coding: utf-8 -*-
"""Prompt construction for local LLM and VLM LOD evaluation."""

from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List, Optional

from .lm_studio_client import image_data_url


def _candidate_summary(candidate: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "label": candidate.get("label"),
        "requested_remaining_ratio": candidate.get("requested_remaining_ratio"),
        "metrics": candidate.get("metrics") or {},
        "status": candidate.get("status"),
    }


def planner_messages(
    source_stats: Dict[str, Any],
    level: int,
    target_ratio: float,
    candidates: Iterable[Dict[str, Any]],
    rule_candidate: str,
    visual_review: Optional[Dict[str, Any]] = None,
    previous_attempts: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    context = {
        "lod_level": int(level),
        "target_remaining_ratio": float(target_ratio),
        "source": source_stats,
        "candidates": [_candidate_summary(item) for item in candidates],
        "rule_based_choice": rule_candidate,
        "visual_review": visual_review,
        "previous_attempts": previous_attempts or [],
    }
    system = (
        "You are a technical artist selecting safe LOD candidates. "
        "Never output code or Maya commands. Choose only an allowed candidate label. "
        "Use retry only when every existing candidate is materially poor. "
        "Retry ratios must remain close to the target. Prefer deterministic metrics, "
        "but use visual review to detect silhouette collapse and visible artifacts."
    )
    user = (
        "Select the best candidate and decide whether one constrained retry is needed. "
        "Return only the required JSON schema. Context:\n" +
        json.dumps(context, ensure_ascii=False, indent=2, sort_keys=True)
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def vlm_messages(
    source_stats: Dict[str, Any],
    level: int,
    target_ratio: float,
    candidates: Iterable[Dict[str, Any]],
    preview_paths: Dict[str, str],
) -> List[Dict[str, Any]]:
    summaries = [_candidate_summary(item) for item in candidates]
    content: List[Dict[str, Any]] = [{
        "type": "text",
        "text": (
            "Compare the source mesh viewport preview with each LOD candidate. "
            "Judge silhouette preservation, missing parts, pinching, holes, and visible reduction artifacts. "
            "Do not judge texture beauty. Return only the required JSON schema.\n"
            "LOD level: {0}\nTarget remaining ratio: {1}\nMetrics: {2}"
        ).format(level, target_ratio, json.dumps(summaries, ensure_ascii=False)),
    }]

    ordered_labels = ["source"] + [str(item.get("label")) for item in candidates]
    for label in ordered_labels:
        path = preview_paths.get(label)
        if not path:
            continue
        content.append({"type": "text", "text": "Preview label: {0}".format(label)})
        content.append({
            "type": "image_url",
            "image_url": {"url": image_data_url(path)},
        })

    return [
        {
            "role": "system",
            "content": "You are a visual LOD quality inspector for 3D production assets.",
        },
        {"role": "user", "content": content},
    ]
