# -*- coding: utf-8 -*-
"""Prompts for production-intent conditioned semantic mapping."""
from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List


def production_intent_messages(
    user_prompt: str,
    preset_name: str,
    source_stats: Dict[str, Any],
    regions: Iterable[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    region_summary = [
        {
            "id": item.get("id"),
            "label": item.get("label"),
            "source": item.get("source"),
            "face_count": len(item.get("face_indices") or []),
            "metadata": item.get("metadata") or {},
        }
        for item in regions
    ]
    context = {
        "preset": preset_name,
        "production_intent": user_prompt,
        "source_mesh": source_stats,
        "allowed_regions": region_summary,
    }
    system = (
        "You are a senior technical artist planning a game-asset LOD importance map. "
        "Translate production intent into five independent 0..1 channels: semantic, silhouette, "
        "deformation, texture, and gameplay importance. Use only the provided region IDs. "
        "Do not invent body parts or regions. Put ambiguous candidates in unresolved_region_ids. "
        "Never output code, Maya commands, topology edits, or prose outside the JSON schema."
    )
    user = (
        "Create a production-intent plan for semantic LOD mapping. Different use cases must be allowed "
        "to produce different region weights for the same mesh. Context:\n" +
        json.dumps(context, ensure_ascii=False, indent=2, sort_keys=True)
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]
