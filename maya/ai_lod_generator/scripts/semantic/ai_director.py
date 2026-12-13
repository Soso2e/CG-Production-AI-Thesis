# -*- coding: utf-8 -*-
"""AI director for the importance map v2 (module D).

The model never paints per-face numbers. It only returns

* per-category x channel multipliers and a channel mix (``plan_policy``),
* label-level deltas interpreting the user's hand painting (``propose_from_user_deltas``),
* label-level deltas that react to measured LOD error (``critique_lod``).

All output is validated and clamped here; every function has a deterministic
fallback and NEVER raises for AI / network / parse failures. Results always
carry ``mode`` ("ai" | "fallback"), ``model`` and ``reason``.

Pure stdlib, Python 3.7+, no Maya imports.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import re
from copy import deepcopy
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from . import presets

try:
    from ..ai.config import normalize_ai_settings
    from ..ai.lm_studio_client import LMStudioClient, LMStudioError, choose_models
except (ImportError, ValueError):
    from ai.config import normalize_ai_settings  # type: ignore
    from ai.lm_studio_client import LMStudioClient, LMStudioError, choose_models  # type: ignore

CHANNELS = presets.CHANNELS

MULT_MIN, MULT_MAX = 0.5, 1.5
DELTA_MIN, DELTA_MAX = -0.5, 0.5
MIN_DELTA_MAGNITUDE = 0.01
MAX_SUGGESTIONS = 24
MAX_TOKENS = 3000

POLICY_SCHEMA_NAME = "importance_policy"
USER_DELTA_SCHEMA_NAME = "importance_user_delta_interpretation"
CRITIQUE_SCHEMA_NAME = "importance_lod_critique"

MIRROR_FACTOR = 0.7
CRITIQUE_NORM_THRESHOLD = 0.6  # error / max error over labels

JOINT_WORDS = ("shoulder", "elbow", "wrist", "hip", "knee", "ankle", "neck", "joint", "knuckle")

SYSTEM_COMMON = (
    "You are a senior technical artist directing an automatic LOD reduction tool. "
    "You must NOT output per-face numbers or face indices. Answer only with category multipliers, "
    "channel mixes or label-level deltas, using exactly the categories, labels and channels given. "
    "Follow the user's production intent. Output JSON only."
)


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def _num(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def suggestion_id(label: str, channel: str) -> str:
    digest = hashlib.md5(("%s|%s" % (label, channel)).encode("utf-8")).hexdigest()
    return "sg_" + digest[:10]


def _make_suggestion(label: str, channel: str, delta: float, reason: str, source: str) -> Dict[str, Any]:
    return {
        "id": suggestion_id(label, channel),
        "target_label": label,
        "channel": channel,
        "delta": round(_clamp(delta, DELTA_MIN, DELTA_MAX), 4),
        "reason": str(reason or "")[:300],
        "source": source,
    }


def _merge_suggestions(items: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One suggestion per id; the largest magnitude wins. Order is stable."""
    best: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    for item in items:
        key = item["id"]
        if key not in best:
            best[key] = item
            order.append(key)
        elif abs(item["delta"]) > abs(best[key]["delta"]):
            best[key] = item
    return [best[k] for k in order][:MAX_SUGGESTIONS]


def _unique_strings(values: Any) -> List[str]:
    out: List[str] = []
    seen = set()
    for value in values or []:
        text = str(value)
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return out


def _fallback_result(reason: str, **payload: Any) -> Dict[str, Any]:
    result = {"mode": "fallback", "model": "", "reason": reason}
    result.update(payload)
    return result


# ---------------------------------------------------------------------------
# shared client / model-selection route (same behaviour as part_labeler.label_parts)
# ---------------------------------------------------------------------------

def _build_messages(system: str, text: str, images: Optional[Sequence[bytes]]) -> List[Dict[str, Any]]:
    if images:
        parts: List[Dict[str, Any]] = [{"type": "text", "text": text}]
        for image in images:
            url = "data:image/png;base64," + base64.b64encode(image).decode("ascii")
            parts.append({"type": "image_url", "image_url": {"url": url}})
        user: Dict[str, Any] = {"role": "user", "content": parts}
    else:
        user = {"role": "user", "content": text}
    return [{"role": "system", "content": system}, user]


def _redact(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    output = deepcopy(messages)
    for message in output:
        content = message.get("content")
        if isinstance(content, list):
            for part in content:
                if part.get("type") == "image_url":
                    part["image_url"] = {"url": "[image omitted]"}
    return output


def _call_ai(ai_settings: Optional[Mapping[str, Any]], client: Any, schema_name: str,
             schema: Dict[str, Any], system: str, text: str,
             images: Optional[Sequence[bytes]], parse: Callable[[Mapping[str, Any]], Dict[str, Any]]
             ) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
    """Run VLM (when images + vision model) then LLM. Returns (payload|None, meta).

    ``parse`` validates/clamps a raw answer and raises ValueError when unusable.
    Never raises for AI failures.
    """
    meta: Dict[str, Any] = {"mode": "fallback", "model": "", "reason": "", "attempts": []}
    try:
        config = normalize_ai_settings(dict(ai_settings or {}))
    except (ValueError, TypeError) as exc:
        meta["reason"] = "AI設定エラー: %s" % exc
        return None, meta
    if config["evaluation_mode"] != "ai_assisted":
        meta["reason"] = "AIモードOFF（rule_based）"
        return None, meta

    attempts: List[Dict[str, Any]] = meta["attempts"]
    try:
        model_client = client or LMStudioClient(config["base_url"], timeout_seconds=config["timeout_seconds"],
                                                api_token=config["api_token"])
    except Exception as exc:  # noqa: BLE001 - never raise for AI failures
        meta["reason"] = "AIクライアント初期化失敗: %s" % exc
        return None, meta
    explicit_planner = str(config.get("planner_model", "") or "").strip()
    explicit_vision = str(config.get("vision_model", "") or "").strip()
    try:
        models = model_client.list_models()
    except Exception as exc:  # noqa: BLE001 - LMStudioError and any transport error
        if explicit_planner or explicit_vision:
            models = []
            attempts.append({"mode": "list_models", "status": "skipped",
                             "reason": "モデル一覧取得失敗のため直接指定モデルを使用: %s" % exc})
        else:
            meta["reason"] = "AIサーバーに接続できません: %s" % exc
            return None, meta
    chosen = choose_models(models, explicit_planner, explicit_vision)
    use_images = list(images) if images else []
    plan: List[Tuple[str, str, List[bytes]]] = []
    if use_images and config.get("use_vlm", True) and chosen["vision_model"]:
        plan.append(("vlm", chosen["vision_model"], use_images))
    if chosen["planner_model"]:
        plan.append(("llm", chosen["planner_model"], []))
    if use_images and config.get("use_vlm", True) and not chosen["vision_model"]:
        attempts.append({"mode": "vlm", "status": "skipped", "reason": "Vision対応モデルが見つかりません"})
    for route, model, route_images in plan:
        messages = _build_messages(system, text, route_images)
        record: Dict[str, Any] = {"mode": route, "model": model, "request": _redact(messages)}
        try:
            raw = model_client.chat_json(model=model, messages=messages, schema_name=schema_name,
                                         schema=schema, temperature=config["temperature"],
                                         max_tokens=MAX_TOKENS)
            record["response"] = raw
            if not isinstance(raw, Mapping):
                raise ValueError("AI応答がobjectではありません")
            payload = parse(raw)
            record["status"] = "ok"
            attempts.append(record)
            meta.update(mode="ai", model=model, reason="", route=route)
            return payload, meta
        except Exception as exc:  # noqa: BLE001 - LMStudioError, ValueError, TypeError, KeyError, ...
            record.update(status="failed", reason=str(exc)[:400])
            attempts.append(record)
    meta["reason"] = ("; ".join("%s: %s" % (a.get("mode"), a.get("reason", "")) for a in attempts)
                      or "利用可能なモデルがありません")
    return None, meta


# ---------------------------------------------------------------------------
# A. plan_policy
# ---------------------------------------------------------------------------

def _categories_from_stats(category_stats: Optional[Sequence[Mapping[str, Any]]]) -> List[str]:
    return _unique_strings(item.get("category") for item in (category_stats or []) if isinstance(item, Mapping))


def _fallback_policy(preset: str, category_stats: Optional[Sequence[Mapping[str, Any]]]) -> Dict[str, Any]:
    spec = presets.get_preset(preset)
    weights = {ch: _clamp(_num(spec["global_weights"].get(ch)) or 0.5, 0.0, 1.0) for ch in CHANNELS}
    keywords = spec.get("keywords") or {}
    multipliers: Dict[str, Dict[str, float]] = {}
    for item in category_stats or []:
        if not isinstance(item, Mapping):
            continue
        category = str(item.get("category", ""))
        if not category or category in multipliers:
            continue
        text = " ".join([category] + [str(x) for x in (item.get("labels") or [])])
        scores = presets._match_scores(text, keywords)
        row = {}
        for ch in CHANNELS:
            w = scores.get(ch, 0.0)
            if w <= 0.0:
                w = weights[ch]
            # 0.5 weight is neutral (x1.0); 1.0 -> x1.5; 0.0 -> x0.5
            row[ch] = round(_clamp(0.5 + w, MULT_MIN, MULT_MAX), 4)
        multipliers[category] = row
    return {"multipliers": multipliers,
            "channel_mix": {ch: round(weights[ch], 4) for ch in CHANNELS},
            "notes": "preset fallback: %s" % preset}


def policy_schema(categories: Sequence[str]) -> Dict[str, Any]:
    mult_row = {
        "type": "object", "additionalProperties": False,
        "properties": {ch: {"type": "number", "minimum": MULT_MIN, "maximum": MULT_MAX} for ch in CHANNELS},
        "required": list(CHANNELS),
    }
    return {
        "type": "object", "additionalProperties": False,
        "properties": {
            "multipliers": {
                "type": "object", "additionalProperties": False,
                "properties": {c: deepcopy(mult_row) for c in categories},
                "required": list(categories),
            },
            "channel_mix": {
                "type": "object", "additionalProperties": False,
                "properties": {ch: {"type": "number", "minimum": 0.0, "maximum": 1.0} for ch in CHANNELS},
                "required": list(CHANNELS),
            },
            "notes": {"type": "string"},
        },
        "required": ["multipliers", "channel_mix", "notes"],
    }


def _parse_policy(raw: Mapping[str, Any], categories: Sequence[str],
                  fallback: Mapping[str, Any]) -> Dict[str, Any]:
    mult_raw = raw.get("multipliers")
    mix_raw = raw.get("channel_mix")
    if not isinstance(mult_raw, Mapping) and not isinstance(mix_raw, Mapping):
        raise ValueError("multipliers/channel_mixがありません")
    valid = 0
    multipliers: Dict[str, Dict[str, float]] = {}
    for category in categories:
        row_raw = mult_raw.get(category) if isinstance(mult_raw, Mapping) else None
        base = fallback["multipliers"].get(category, {ch: 1.0 for ch in CHANNELS})
        row = {}
        for ch in CHANNELS:
            value = _num(row_raw.get(ch)) if isinstance(row_raw, Mapping) else None
            if value is None:
                row[ch] = base[ch]
            else:
                row[ch] = round(_clamp(value, MULT_MIN, MULT_MAX), 4)
                valid += 1
        multipliers[category] = row
    mix: Dict[str, float] = {}
    for ch in CHANNELS:
        value = _num(mix_raw.get(ch)) if isinstance(mix_raw, Mapping) else None
        if value is None:
            mix[ch] = fallback["channel_mix"][ch]
        else:
            mix[ch] = round(_clamp(value, 0.0, 1.0), 4)
            valid += 1
    if valid == 0:
        raise ValueError("有効な数値がありません")
    return {"multipliers": multipliers, "channel_mix": mix, "notes": str(raw.get("notes", ""))[:400]}


def plan_policy(user_prompt: str, preset: str, category_stats: Optional[Sequence[Mapping[str, Any]]],
                ai_settings: Optional[Mapping[str, Any]], client: Any = None) -> Dict[str, Any]:
    """Per-category x channel multipliers (0.5..1.5) and a channel mix (0..1).

    Returns ``{"mode","model","reason","multipliers","channel_mix","notes"}``.
    """
    categories = _categories_from_stats(category_stats)
    fallback = _fallback_policy(preset, category_stats)
    if not categories:
        return _fallback_result("カテゴリ情報がありません", **fallback)
    stats = [{"category": str(i.get("category", "")), "faces": i.get("faces"),
              "labels": list(i.get("labels") or [])[:12]}
             for i in category_stats or [] if isinstance(i, Mapping)]
    context = {
        "production_intent": str(user_prompt or "").strip(),
        "preset": preset,
        "preset_prompt": presets.get_preset(preset).get("prompt", ""),
        "categories": stats,
        "channels": list(CHANNELS),
    }
    text = ("Choose, for each category, a multiplier (%.1f..%.1f, 1.0 = neutral) per importance channel, and a "
            "0..1 weight per channel for the combined map.\n" % (MULT_MIN, MULT_MAX)
            + json.dumps(context, ensure_ascii=False, sort_keys=True))
    payload, meta = _call_ai(ai_settings, client, POLICY_SCHEMA_NAME, policy_schema(categories), SYSTEM_COMMON,
                             text, None, lambda raw: _parse_policy(raw, categories, fallback))
    if payload is None:
        out = dict(fallback)
        out.update(mode="fallback", model="", reason=meta["reason"], attempts=meta["attempts"])
        return out
    payload.update(mode="ai", model=meta["model"], reason="", attempts=meta["attempts"])
    return payload


# ---------------------------------------------------------------------------
# suggestion schema / parsing shared by B and C
# ---------------------------------------------------------------------------

def _suggestion_schema(labels: Sequence[str], with_issues: bool) -> Dict[str, Any]:
    label_enum = list(labels) or [""]
    props: Dict[str, Any] = {
        "suggestions": {
            "type": "array", "maxItems": MAX_SUGGESTIONS,
            "items": {
                "type": "object", "additionalProperties": False,
                "properties": {
                    "target_label": {"type": "string", "enum": label_enum},
                    "channel": {"type": "string", "enum": list(CHANNELS)},
                    "delta": {"type": "number", "minimum": DELTA_MIN, "maximum": DELTA_MAX},
                    "reason": {"type": "string"},
                },
                "required": ["target_label", "channel", "delta", "reason"],
            },
        },
    }
    required = ["suggestions"]
    if with_issues:
        props["issues"] = {
            "type": "array", "maxItems": MAX_SUGGESTIONS,
            "items": {
                "type": "object", "additionalProperties": False,
                "properties": {"label": {"type": "string", "enum": label_enum}, "problem": {"type": "string"}},
                "required": ["label", "problem"],
            },
        }
        required.append("issues")
    return {"type": "object", "additionalProperties": False, "properties": props, "required": required}


def _parse_suggestions(raw: Mapping[str, Any], labels: Sequence[str], with_issues: bool) -> Dict[str, Any]:
    items = raw.get("suggestions")
    if not isinstance(items, list):
        raise ValueError("suggestionsがlistではありません")
    allowed = set(labels)
    parsed: List[Dict[str, Any]] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        label = str(item.get("target_label", ""))
        channel = str(item.get("channel", ""))
        delta = _num(item.get("delta"))
        if label not in allowed or channel not in CHANNELS or delta is None:
            continue
        delta = _clamp(delta, DELTA_MIN, DELTA_MAX)
        if abs(delta) < MIN_DELTA_MAGNITUDE:
            continue
        parsed.append(_make_suggestion(label, channel, delta, str(item.get("reason", "")), "ai"))
    payload: Dict[str, Any] = {"suggestions": _merge_suggestions(parsed)}
    if with_issues:
        issues = []
        for item in raw.get("issues") or []:
            if isinstance(item, Mapping) and str(item.get("label", "")) in allowed:
                issues.append({"label": str(item["label"]), "problem": str(item.get("problem", ""))[:300]})
        payload["issues"] = issues[:MAX_SUGGESTIONS]
    return payload


# ---------------------------------------------------------------------------
# B. propose_from_user_deltas
# ---------------------------------------------------------------------------

_SIDE_TOKEN = re.compile(r"(?<![a-z])(left|right|l|r)(?![a-z])", re.IGNORECASE)
_SWAP = {"left": "right", "right": "left", "l": "r", "r": "l"}


def _mirror_label(label: str) -> Optional[str]:
    """left_arm <-> right_arm, l_elbow <-> r_elbow, Arm_L <-> Arm_R. None when no side token."""
    match = _SIDE_TOKEN.search(label)
    if not match:
        return None
    token = match.group(1)
    swapped = _SWAP[token.lower()]
    if token.isupper():
        swapped = swapped.upper()
    elif token[0].isupper():
        swapped = swapped.capitalize()
    return label[:match.start(1)] + swapped + label[match.end(1):]


def _joint_word(label: str) -> Optional[str]:
    lowered = label.lower()
    for word in JOINT_WORDS:
        if word in lowered:
            return word
    return None


def _fallback_user_suggestions(summary: Sequence[Mapping[str, Any]], labels: Sequence[str]) -> List[Dict[str, Any]]:
    allowed = set(labels)
    edited = set()
    rows = []
    for item in summary or []:
        if not isinstance(item, Mapping):
            continue
        label = str(item.get("label", ""))
        channel = str(item.get("channel", ""))
        delta = _num(item.get("mean_delta"))
        if label not in allowed or channel not in CHANNELS or delta is None or abs(delta) < MIN_DELTA_MAGNITUDE:
            continue
        rows.append((label, channel, delta))
        edited.add((label, channel))
    out: List[Dict[str, Any]] = []
    for label, channel, delta in rows:
        scaled = delta * MIRROR_FACTOR
        counterpart = _mirror_label(label)
        if counterpart and counterpart in allowed and counterpart != label and (counterpart, channel) not in edited:
            out.append(_make_suggestion(counterpart, channel, scaled,
                                        "左右対称: %s の手塗り(%+.2f)を反映" % (label, delta), "rule"))
        word = _joint_word(label)
        if word and channel == "deformation_importance":
            for other in labels:
                if other == label or other == counterpart or (other, channel) in edited:
                    continue
                if _joint_word(other):
                    out.append(_make_suggestion(other, channel, scaled,
                                                "同種の関節: %s の手塗り(%+.2f)を反映" % (label, delta), "rule"))
    return _merge_suggestions(out)


def propose_from_user_deltas(summary: Sequence[Mapping[str, Any]], labels: Sequence[str], user_prompt: str,
                             ai_settings: Optional[Mapping[str, Any]], client: Any = None) -> Dict[str, Any]:
    """Interpret the user's hand painting and propose label-level deltas.

    ``summary`` items: ``{label, category, side, channel, mean_delta, faces}``.
    Returns ``{"mode","model","reason","suggestions":[...]}``.
    """
    labels = _unique_strings(labels)
    fallback = _fallback_user_suggestions(summary, labels)
    if not labels or not summary:
        return _fallback_result("手塗り差分またはラベルがありません", suggestions=fallback)
    context = {
        "production_intent": str(user_prompt or "").strip(),
        "labels": labels,
        "channels": list(CHANNELS),
        "user_delta_summary": [
            {"label": i.get("label"), "category": i.get("category"), "side": i.get("side"),
             "channel": i.get("channel"), "mean_delta": i.get("mean_delta"), "faces": i.get("faces")}
            for i in summary if isinstance(i, Mapping)
        ][:60],
    }
    text = ("The artist hand-painted these importance deltas per label. Infer the intent and suggest additional "
            "label-level deltas (%.1f..%.1f) for OTHER labels that should follow (symmetric counterparts, similar "
            "parts). Do not repeat the painted labels. Return an empty list if nothing generalises.\n"
            % (DELTA_MIN, DELTA_MAX) + json.dumps(context, ensure_ascii=False, sort_keys=True))
    payload, meta = _call_ai(ai_settings, client, USER_DELTA_SCHEMA_NAME, _suggestion_schema(labels, False),
                             SYSTEM_COMMON, text, None, lambda raw: _parse_suggestions(raw, labels, False))
    if payload is None:
        return _fallback_result(meta["reason"], suggestions=fallback, attempts=meta["attempts"])
    payload.update(mode="ai", model=meta["model"], reason="", attempts=meta["attempts"])
    return payload


# ---------------------------------------------------------------------------
# C. critique_lod
# ---------------------------------------------------------------------------

def _feedback_stats(feedback: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    rows = []
    stats = feedback.get("stats") if isinstance(feedback, Mapping) else None
    for item in stats or []:
        if not isinstance(item, Mapping) or not str(item.get("label", "")):
            continue
        mean = _num(item.get("mean"))
        rows.append({
            "label": str(item["label"]), "category": str(item.get("category", "")),
            "side": str(item.get("side", "")), "mean": mean if mean is not None else 0.0,
            "p95": _num(item.get("p95")) if _num(item.get("p95")) is not None else (mean or 0.0),
            "faces": item.get("faces"),
        })
    return rows


def _fallback_critique(stats: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    peak = max([s["mean"] for s in stats] or [0.0])
    suggestions: List[Dict[str, Any]] = []
    issues: List[Dict[str, Any]] = []
    if peak > 0.0:
        ranked = sorted(stats, key=lambda s: -s["mean"])
        for item in ranked:
            norm = item["mean"] / peak
            if norm <= CRITIQUE_NORM_THRESHOLD:
                continue
            joint = _joint_word(item["label"]) is not None
            channel = "deformation_importance" if joint else "silhouette_importance"
            delta = 0.1 + 0.3 * norm
            suggestions.append(_make_suggestion(
                item["label"], channel, delta,
                "LOD誤差が大きい(mean=%.4g, p95=%.4g)" % (item["mean"], item["p95"]), "rule"))
            issues.append({"label": item["label"],
                           "problem": "high geometric error (normalized %.2f)" % norm})
    return {"suggestions": _merge_suggestions(suggestions), "issues": issues[:MAX_SUGGESTIONS]}


def critique_lod(feedback: Optional[Mapping[str, Any]], images_png: Optional[Sequence[bytes]], user_prompt: str,
                 ai_settings: Optional[Mapping[str, Any]], client: Any = None) -> Dict[str, Any]:
    """Critique a generated LOD from per-label error stats (and optional images).

    ``feedback`` = ``{"stats":[{label, category, side, mean, p95, faces}], "summary":{...}}``.
    Uses the vision model when ``images_png`` are given and a vision model exists, else the LLM.
    Returns ``{"mode","model","reason","suggestions":[...],"issues":[{label,problem}]}``.
    """
    stats = _feedback_stats(feedback)
    labels = _unique_strings(s["label"] for s in stats)
    fallback = _fallback_critique(stats)
    if not stats:
        return _fallback_result("LODフィードバック統計がありません", **fallback)
    summary = feedback.get("summary") if isinstance(feedback, Mapping) else None
    context = {
        "production_intent": str(user_prompt or "").strip(),
        "labels": labels,
        "channels": list(CHANNELS),
        "per_label_error": sorted(stats, key=lambda s: -s["mean"])[:60],
        "summary": summary if isinstance(summary, Mapping) else {},
    }
    if images_png:
        intro = ("Images: error heat maps and/or source-vs-LOD comparison sheets (several views). "
                 "Judge what visibly degraded.\n")
    else:
        intro = "No images; judge from the per-label error statistics (errors are normalised by bbox diagonal).\n"
    text = (intro + "Name labels that lost too much (issues) and suggest label-level importance deltas "
            "(%.1f..%.1f) to protect them on the next LOD run; prefer silhouette for outline loss and deformation "
            "for joint areas. Negative deltas are allowed for labels that wasted budget.\n" % (DELTA_MIN, DELTA_MAX)
            + json.dumps(context, ensure_ascii=False, sort_keys=True))
    payload, meta = _call_ai(ai_settings, client, CRITIQUE_SCHEMA_NAME, _suggestion_schema(labels, True),
                             SYSTEM_COMMON, text, list(images_png) if images_png else None,
                             lambda raw: _parse_suggestions(raw, labels, True))
    if payload is None:
        return _fallback_result(meta["reason"], attempts=meta["attempts"], **fallback)
    payload.update(mode="ai", model=meta["model"], reason="", attempts=meta["attempts"])
    return payload
