# -*- coding: utf-8 -*-
"""AI semantic labelling of geometry parts (VLM -> LLM -> explicit fallback).

The model only *labels* parts that segmentation already found; it never
invents regions or face sets. Every region must be answered; ``unknown`` is
the required answer when the evidence is weak, and labels below
``contract.MIN_LABEL_CONFIDENCE`` are treated as unknown by all consumers.
Geometric minimum constraints are never lowered by the AI.
"""
from __future__ import annotations

import base64
import json
from copy import deepcopy
from typing import Any, Dict, List, Mapping, Optional

from . import contract, landmarks as landmark_utils

try:
    from ..ai.config import normalize_ai_settings
    from ..ai.lm_studio_client import LMStudioClient, LMStudioError, choose_models
except (ImportError, ValueError):
    from ai.config import normalize_ai_settings  # type: ignore
    from ai.lm_studio_client import LMStudioClient, LMStudioError, choose_models  # type: ignore

SCHEMA_NAME = "semantic_part_labels"
MAX_TOKENS = 4000


def label_schema(region_ids: List[str]) -> Dict[str, Any]:
    weights = {
        "type": "object",
        "additionalProperties": False,
        "properties": {c: {"type": "number", "minimum": 0.0, "maximum": 1.0} for c in contract.CHANNELS},
        "required": list(contract.CHANNELS),
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "asset_summary": {"type": "string"},
            "regions": {
                "type": "array",
                "maxItems": max(1, len(region_ids)),
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "region_id": {"type": "string", "enum": list(region_ids)},
                        "category": {"type": "string", "enum": list(contract.CATEGORIES)},
                        "label": {"type": "string"},
                        "side": {"type": "string", "enum": list(contract.SIDES)},
                        "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                        "importance": weights,
                        "protection_policy": {"type": "string", "enum": list(contract.POLICIES)},
                        "rationale": {"type": "string"},
                    },
                    "required": ["region_id", "category", "label", "side", "confidence", "importance",
                                 "protection_policy", "rationale"],
                },
            },
            "uncertain_region_ids": {"type": "array", "items": {"type": "string", "enum": list(region_ids)}},
        },
        "required": ["asset_summary", "regions", "uncertain_region_ids"],
    }


def region_table(document: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Compact, AI-facing description of every partition region."""
    rows = []
    for index, region in enumerate(contract.partition_regions(document)):
        d = region.get("descriptors") or {}
        rows.append({
            "number_in_image": index,
            "region_id": region["region_id"],
            "role": region.get("role"),
            "area_ratio": region.get("area_ratio"),
            "triangles": region.get("triangle_count"),
            "parent_id": region.get("parent_id"),
            "children_ids": region.get("children_ids"),
            "depth_from_core": region.get("depth"),
            "symmetry_pair_id": region.get("symmetry_pair_id"),
            "symmetry_side": region.get("symmetry_side"),
            "position_pca": d.get("position_pca"),
            "extent_pca": d.get("extent_pca"),
            "elongation": d.get("elongation"),
            "diameter_ratio_to_core": d.get("diameter_ratio_to_core"),
            "distance_from_center_ratio": d.get("distance_from_center_ratio"),
            "separate_shells_attached": region.get("attached_shell_count", 0),
            "metadata_overlap": region.get("metadata_overlap") or {},
        })
    return rows


def build_messages(document: Mapping[str, Any], user_prompt: str, preset: str,
                   image_png: Optional[bytes] = None) -> List[Dict[str, Any]]:
    system = (
        "You are a senior technical artist labelling parts of ONE game mesh for LOD reduction. "
        "Parts were found by geometry only (geodesic level sets, thickness, symmetry); they are numbered "
        "in the image and listed as JSON. Views are oriented upright along the scene up-axis (front, back, "
        "and two side views). Use only the given region IDs and answer every region exactly once. "
        "If user_landmarks are provided, treat them as high-priority ground-truth anchors placed by the artist "
        "on the orthographic views: honour their labels/categories/importance for the anchored regions and use "
        "them to disambiguate neighbouring and symmetric parts. If the evidence does not clearly identify a part, "
        "use category 'unknown' with low confidence - a wrong confident label is worse than 'unknown'. Do not assume "
        "the asset is a humanoid unless user_landmarks or geometry clearly show it. 'side' is from the asset's own "
        "point of view only when you can tell; otherwise 'unknown'. Importance channels are 0..1. protection_policy: "
        "preserve_shape (keep nearly all detail), preserve_silhouette (keep outline and cross-section, simplify "
        "interior), balanced, reduce_aggressively (barely visible). Thin elongated parts must keep their silhouette "
        "at low LODs: never choose reduce_aggressively for a visible limb, tail, weapon or handle just to protect "
        "another part. Follow the user's production intent when it names priorities. Output JSON only."
    )
    context = {
        "production_intent": str(user_prompt or "").strip(),
        "preset": preset,
        "source": {k: document.get("source", {}).get(k) for k in ("face_count", "triangle_count", "component_count")},
        "regions": region_table(document),
    }
    user_landmarks = document.get("user_landmarks") or []
    if user_landmarks:
        context["user_landmarks"] = [
            {
                "pin_number": item.get("pin_number"),
                "label": item.get("label"),
                "category": item.get("category"),
                "side": item.get("side"),
                "protection_policy": item.get("protection_policy"),
                "importance": item.get("importance"),
                "region_id": item.get("region_id"),
                "region_number_in_image": item.get("region_number_in_image"),
            }
            for item in user_landmarks
        ]
    text = ("Label each region. Image: 2x2 views (front/back along the thinnest axis, two side views), "
            "colours and numbers = number_in_image.\n" if image_png else
            "No image is available; label from the geometric descriptors only and be conservative.\n")
    text += json.dumps(context, ensure_ascii=False, indent=1, sort_keys=True)
    if image_png:
        url = "data:image/png;base64," + base64.b64encode(image_png).decode("ascii")
        user: Dict[str, Any] = {"role": "user", "content": [
            {"type": "text", "text": text},
            {"type": "image_url", "image_url": {"url": url}},
        ]}
    else:
        user = {"role": "user", "content": text}
    return [{"role": "system", "content": system}, user]


def redact_messages(messages: List[Dict[str, Any]], image_ref: str = "") -> List[Dict[str, Any]]:
    """Report-safe copy: image bytes replaced by a file reference."""
    output = deepcopy(messages)
    for message in output:
        content = message.get("content")
        if isinstance(content, list):
            for part in content:
                if part.get("type") == "image_url":
                    part["image_url"] = {"url": image_ref or "[image omitted]"}
    return output


def apply_labels(document: Dict[str, Any], payload: Mapping[str, Any], source: str) -> List[str]:
    """Validate a model answer and write ``semantic`` of each region. Returns warnings."""
    warnings: List[str] = []
    regions = contract.region_lookup(document)
    partition = {r["region_id"] for r in contract.partition_regions(document)}
    answered = set()
    uncertain = set(str(x) for x in payload.get("uncertain_region_ids") or [])
    for item in payload.get("regions") or []:
        region_id = str(item.get("region_id", ""))
        if region_id not in partition:
            warnings.append("AIが未知のRegion IDを返しました: %s（無視）" % region_id)
            continue
        if region_id in answered:
            warnings.append("AIが同じRegionを重複回答しました: %s（最初を採用）" % region_id)
            continue
        answered.add(region_id)
        semantic = contract.default_semantic()
        category = str(item.get("category", "unknown"))
        semantic["category"] = category if category in contract.CATEGORIES else "unknown"
        semantic["label"] = str(item.get("label", ""))[:80] or semantic["category"]
        side = str(item.get("side", "unknown"))
        semantic["side"] = side if side in contract.SIDES else "unknown"
        semantic["confidence"] = contract.clamp01(item.get("confidence"))
        if region_id in uncertain:
            semantic["confidence"] = min(semantic["confidence"], contract.MIN_LABEL_CONFIDENCE - 0.01)
        importance = item.get("importance") or {}
        semantic["importance"] = {c: contract.clamp01(importance.get(c), 0.5) for c in contract.CHANNELS}
        policy = str(item.get("protection_policy", "balanced"))
        semantic["protection_policy"] = policy if policy in contract.POLICIES else "balanced"
        semantic["rationale"] = str(item.get("rationale", ""))[:400]
        semantic["label_source"] = source
        region = regions[region_id]
        if region.get("role") in ("protrusion", "segment") and semantic["protection_policy"] == "reduce_aggressively" \
                and float(region.get("area_ratio", 0)) >= 0.01:
            # Thin visible parts are exactly what collapsed in the user's run.
            semantic["protection_policy"] = "preserve_silhouette"
            warnings.append("%s: 細長い可視パーツへのreduce_aggressivelyをpreserve_silhouetteへ補正" % region_id)
        if contract.effective_category(semantic) == "unknown" and semantic["category"] != "unknown":
            semantic["rationale"] = ("[low confidence: treated as unknown] " + semantic["rationale"])[:400]
        region["semantic"] = semantic
    for region_id in sorted(partition - answered):
        warnings.append("AIが%sに回答しなかったため幾何フォールバックを使用" % region_id)
        regions[region_id]["semantic"] = geometric_semantic(regions[region_id])
    return warnings


def geometric_semantic(region: Mapping[str, Any]) -> Dict[str, Any]:
    """Deterministic, label-free protection from geometry only (no semantic claim)."""
    role = region.get("role")
    d = region.get("descriptors") or {}
    elongation = float(d.get("elongation", 0.0) or 0.0)
    thin = float(d.get("diameter_ratio_to_core", 1.0) or 1.0) < 0.6
    semantic = contract.default_semantic()
    semantic["label"] = {"core": "main body (unlabelled)", "protrusion": "protruding part (unlabelled)",
                         "segment": "connecting segment (unlabelled)",
                         "isolated_shell": "separate shell (unlabelled)"}.get(role, "part (unlabelled)")
    importance = {c: 0.5 for c in contract.CHANNELS}
    if role in ("protrusion", "segment") and (elongation >= 1.5 or thin):
        importance["silhouette_importance"] = 0.85
        importance["deformation_importance"] = 0.6
        semantic["protection_policy"] = "preserve_silhouette"
        semantic["rationale"] = "geometry: thin/elongated part, silhouette and cross-section protected"
    elif role == "core":
        importance["silhouette_importance"] = 0.7
        semantic["protection_policy"] = "balanced"
        semantic["rationale"] = "geometry: main body"
    else:
        semantic["protection_policy"] = "balanced"
        semantic["rationale"] = "geometry: no semantic evidence"
    semantic["importance"] = importance
    semantic["label_source"] = "fallback"
    semantic["confidence"] = 0.0
    return semantic


def apply_fallback(document: Dict[str, Any], reason: str) -> None:
    for region in contract.partition_regions(document):
        region["semantic"] = geometric_semantic(region)
    user_landmarks = document.get("user_landmarks") or []
    applied = landmark_utils.apply_landmarks_to_fallback(document, user_landmarks) if user_landmarks else 0
    notice = (
        "AI/VLM未使用: ユーザー配置ランドマーク（%d件）と幾何ベース保護を適用しました。" % applied
        if applied else
        "AI/VLM未使用: 部位の意味ラベルは付与していません（幾何ベースの保護のみ）。"
    )
    document["ai"] = {"mode": "fallback", "status": "fallback", "reason": reason, "model": "",
                      "notice": notice}


def label_parts(document: Dict[str, Any], user_prompt: str, preset: str, ai_settings: Mapping[str, Any],
                image_png: Optional[bytes] = None, image_ref: str = "",
                client: Optional[LMStudioClient] = None) -> Dict[str, Any]:
    """Fill ``regions[*].semantic`` and ``document['ai']``. Never raises for AI failures."""
    try:
        config = normalize_ai_settings(dict(ai_settings or {}))
    except ValueError as exc:
        apply_fallback(document, "AI設定エラー: %s" % exc)
        return document
    if config["evaluation_mode"] != "ai_assisted":
        apply_fallback(document, "AIモードOFF（rule_based）")
        return document
    region_ids = [r["region_id"] for r in contract.partition_regions(document)]
    model_client = client or LMStudioClient(config["base_url"], timeout_seconds=config["timeout_seconds"],
                                            api_token=config["api_token"])
    attempts: List[Dict[str, Any]] = []
    explicit_planner = str(config.get("planner_model", "") or "").strip()
    explicit_vision = str(config.get("vision_model", "") or "").strip()
    try:
        models = model_client.list_models()
    except LMStudioError as exc:
        if explicit_planner or explicit_vision:
            models = []
            attempts.append({
                "mode": "list_models",
                "status": "skipped",
                "reason": "モデル一覧取得失敗のため直接指定モデルを使用: %s" % exc,
            })
        else:
            apply_fallback(document, "AIサーバーに接続できません: %s" % exc)
            return document
    chosen = choose_models(models, explicit_planner, explicit_vision)
    plan = []
    if image_png and config.get("use_vlm", True) and chosen["vision_model"]:
        plan.append(("vlm", chosen["vision_model"], image_png))
    if chosen["planner_model"]:
        plan.append(("llm", chosen["planner_model"], None))
    if image_png and config.get("use_vlm", True) and not chosen["vision_model"]:
        attempts.append({"mode": "vlm", "status": "skipped", "reason": "Vision対応モデルが見つかりません"})
    for mode, model, image in plan:
        messages = build_messages(document, user_prompt, preset, image)
        record = {"mode": mode, "model": model, "request": redact_messages(messages, image_ref)}
        try:
            raw = model_client.chat_json(model=model, messages=messages, schema_name=SCHEMA_NAME,
                                         schema=label_schema(region_ids), temperature=config["temperature"],
                                         max_tokens=MAX_TOKENS)
            record["response"] = raw
            warnings = apply_labels(document, raw, mode)
            record.update(status="ok", warnings=warnings)
            attempts.append(record)
            document["ai"] = {"mode": mode, "status": "ok", "reason": "", "model": model,
                              "asset_summary": str(raw.get("asset_summary", ""))[:400],
                              "warnings": warnings, "attempts": attempts}
            return document
        except (LMStudioError, ValueError, TypeError, KeyError) as exc:
            record.update(status="failed", reason=str(exc)[:400])
            attempts.append(record)
    apply_fallback(document, "; ".join("%s: %s" % (a["mode"], a.get("reason", "")) for a in attempts)
                   or "利用可能なモデルがありません")
    document["ai"]["attempts"] = attempts
    return document
