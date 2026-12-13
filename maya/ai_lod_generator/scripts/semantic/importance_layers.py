# -*- coding: utf-8 -*-
"""Layered importance map (base + AI + user deltas) -> legacy semantic map.

Pure Python (stdlib only), no Maya imports.  All public functions are pure:
they deep-copy their inputs and return new dicts, so callers implement undo by
keeping earlier documents.

Layer document (JSON serialisable; stored as ``report["importance_layers"]``)::

    {"version": 1, "face_count": N,
     "base": {channel: [N floats]},
     "ai": {"multipliers": {category: {channel: float}},
            "deltas": {channel: {"<face>": float}},
            "channel_mix": {channel: float},
            "accepted": [suggestion, ...]},
     "user": {"deltas": {channel: {"<face>": float}},
              "strokes": [{"channel", "faces_count", "value", "mode",
                           "mirror", "label_hint"}]},
     "face_labels": [...], "face_categories": [...], "face_sides": [...]}

Face-key convention: inside the document every face-index dict key is a
``str`` (so ``json.dumps``/``loads`` round-trips unchanged).  Every function
accepts ``int`` or ``str`` keys on input.

composite(face) = clamp(base * multiplier(category, channel) + ai_delta + user_delta)
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from .presets import CHANNELS

try:  # reuse the reducer weighting; fall back to local copies if unavailable
    from ..reducers import semantic_vertex_weights as _svw
except Exception:  # pragma: no cover - import layout differs inside some hosts
    try:
        from reducers import semantic_vertex_weights as _svw  # type: ignore
    except Exception:
        _svw = None

LAYERS_VERSION = 1
_FALLBACK_UI_WEIGHTS = {
    "semantic_importance": 1.0,
    "silhouette_importance": 1.0,
    "deformation_importance": 1.0,
    "texture_importance": 0.6,
    "gameplay_importance": 1.0,
}
DEFAULT_CHANNEL_MIX = dict(getattr(_svw, "DEFAULT_UI_WEIGHTS", _FALLBACK_UI_WEIGHTS))


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))


def _face_key(key: Any) -> str:
    return str(int(key))


def _normalize_channel(channel: str) -> str:
    name = str(channel)
    if name in CHANNELS or name == "combined":
        return name
    if name + "_importance" in CHANNELS:
        return name + "_importance"
    raise ValueError("Unknown channel: {0}".format(channel))


def _summary(values: Sequence[float]) -> Dict[str, float]:
    data = [float(v) for v in values]
    if not data:
        return {"minimum": 0.0, "maximum": 0.0, "average": 0.0, "nonzero": 0}
    return {
        "minimum": min(data),
        "maximum": max(data),
        "average": sum(data) / float(len(data)),
        "nonzero": sum(1 for v in data if v > 0.0),
    }


def new_layers(
    base_channels: Mapping[str, Sequence[float]],
    face_labels: Optional[Sequence[str]] = None,
    face_categories: Optional[Sequence[str]] = None,
    face_sides: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Create an empty layer document around ``base_channels`` (clamped to 0..1)."""
    count = 0
    for channel in CHANNELS:
        if channel in base_channels:
            count = max(count, len(base_channels[channel]))
    if not count:
        count = max(len(face_labels or ()), len(face_categories or ()), len(face_sides or ()))
    base = {}
    for channel in CHANNELS:
        raw = list(base_channels.get(channel) or [])
        if raw and len(raw) != count:
            raise ValueError("Channel {0} length {1} != face_count {2}".format(channel, len(raw), count))
        base[channel] = [_clamp(v) for v in raw] if raw else [0.0] * count

    def _pad(seq, default):
        out = [str(item) for item in (seq or [])][:count]
        return out + [default] * (count - len(out))

    return {
        "version": LAYERS_VERSION,
        "face_count": count,
        "base": base,
        "ai": {
            "multipliers": {},
            "deltas": {channel: {} for channel in CHANNELS},
            "channel_mix": dict(DEFAULT_CHANNEL_MIX),
            "accepted": [],
        },
        "user": {"deltas": {channel: {} for channel in CHANNELS}, "strokes": []},
        "face_labels": _pad(face_labels, ""),
        "face_categories": _pad(face_categories, ""),
        "face_sides": _pad(face_sides, "center"),
    }


def _delta_value(table: Mapping[Any, float], face: int) -> float:
    if face in table:  # int key (tolerated)
        return float(table[face])
    return float(table.get(str(face), 0.0))


def _normalized_delta_table(table: Mapping[Any, float]) -> Dict[str, float]:
    return {_face_key(k): float(v) for k, v in (table or {}).items()}


def _str_keyed_table(table: Any) -> Dict[str, float]:
    """Return ``table`` itself when every key is already ``str`` (the document invariant).

    Only a table with stray int keys (JSON-unsafe callers) is rebuilt, so the
    brush hot path never re-creates large delta tables.
    """
    if isinstance(table, dict) and all(isinstance(k, str) for k in table):
        return table
    return _normalized_delta_table(table or {})


def _multiplier(layers: Mapping[str, Any], category: str, channel: str) -> float:
    mults = (layers.get("ai") or {}).get("multipliers") or {}
    entry = mults.get(category)
    if entry is None:
        entry = mults.get("*") or {}
    try:
        return float(entry.get(channel, 1.0))
    except (TypeError, ValueError):
        return 1.0


def _composite_face(layers, channel, face, ai_table, user_table, targets, cats) -> float:
    if str(face) in targets:
        return _clamp(targets[str(face)])
    base = layers["base"][channel][face]
    mult = _multiplier(layers, cats[face] if face < len(cats) else "", channel)
    return _clamp(base * mult + _delta_value(ai_table, face) + _delta_value(user_table, face))


def composite(layers: Mapping[str, Any]) -> Dict[str, List[float]]:
    """Compose automatic values, legacy deltas and absolute user paint."""
    count = int(layers.get("face_count", 0))
    cats = list(layers.get("face_categories") or [])
    cats += [""] * (count - len(cats))
    result: Dict[str, List[float]] = {}
    for channel in CHANNELS:
        base = layers["base"].get(channel) or [0.0] * count
        mults = {cat: _multiplier(layers, cat, channel) for cat in set(cats)}
        ai_table = _normalized_delta_table((layers.get("ai") or {}).get("deltas", {}).get(channel, {}))
        user_table = _normalized_delta_table((layers.get("user") or {}).get("deltas", {}).get(channel, {}))
        values = [base[i] * mults[cats[i]] for i in range(count)]
        for table in (ai_table, user_table):
            for key, delta in table.items():
                i = int(key)
                if 0 <= i < count:
                    values[i] += delta
        values = [_clamp(v) for v in values]
        for key, value in _normalized_delta_table(
                (layers.get("user") or {}).get("targets", {}).get(channel, {})).items():
            i = int(key)
            if 0 <= i < count:
                values[i] = _clamp(value)
        result[channel] = values
    return result


def combined(
    channels: Mapping[str, Sequence[float]],
    channel_mix: Optional[Mapping[str, float]] = None,
) -> List[float]:
    """Single importance value per face.

    ``w_c`` = ``reducers.semantic_vertex_weights.effective_channel_weights(None, channel_mix)``
    (channel_mix replaces ``DEFAULT_UI_WEIGHTS``).  Per face::

        mean = sum(w_c * v_c) / sum(w_c)
        peak = max(v_c * min(1, w_c / max_w))
        combined = clamp(0.5 * mean + 0.5 * peak)

    so a single strong channel still protects the face.
    """
    weights = _channel_weights(channel_mix)
    wsum = sum(weights.values())
    count = 0
    for channel in CHANNELS:
        if channel in channels:
            count = max(count, len(channels[channel]))
    if count == 0 or wsum <= 1.0e-12:
        return [0.0] * count
    wmax = max(weights.values())
    active = [(ch, weights[ch], min(1.0, weights[ch] / wmax)) for ch in CHANNELS
              if ch in channels and weights[ch] > 0.0]
    out = []
    for i in range(count):
        total = 0.0
        peak = 0.0
        for ch, w, scale in active:
            v = float(channels[ch][i])
            total += w * v
            if v * scale > peak:
                peak = v * scale
        out.append(_clamp(0.5 * (total / wsum) + 0.5 * peak))
    return out


def _channel_weights(channel_mix: Optional[Mapping[str, float]]) -> Dict[str, float]:
    if _svw is not None:
        return _svw.effective_channel_weights(None, channel_mix)
    merged = dict(_FALLBACK_UI_WEIGHTS)
    for k, v in (channel_mix or {}).items():
        if k in CHANNELS:
            merged[k] = max(0.0, float(v))
    return merged


def combined_map(layers, channels, mix):
    values = combined(channels, mix)
    for key, value in ((layers.get("user") or {}).get("targets", {}).get("combined") or {}).items():
        if 0 <= int(key) < len(values):
            values[int(key)] = _clamp(value)
    return values


def paint(
    layers: Mapping[str, Any],
    channel: str,
    faces: Iterable[int],
    value: float,
    mode: str = "set",
    mirror_map: Optional[Sequence[int]] = None,
    falloff: Optional[Mapping[Any, float]] = None,
    inplace: bool = False,
    stroke_id: Optional[Any] = None,
    touched: Optional[set] = None,
) -> Dict[str, Any]:
    """Write the value the user sees after a stroke as an absolute target.

    ``mode="set"``: composite at the faces becomes ``value`` (blended by
    ``falloff`` weight 0..1 when given: ``cur + (value-cur)*w``).
    ``mode="add"``: the visible value changes by ``value * w`` (value may be negative).
    ``mirror_map[f]`` (``-1`` = none) also paints the mirrored face.
    ``channel="combined"`` distributes to every channel proportionally to
    ``ai.channel_mix`` and iterates so the *combined* value reaches the target.

    Brush hot path: ``inplace=True`` mutates ``layers`` instead of deep-copying
    it, and only the painted faces are touched (cost ~ brush size, not mesh
    size).  Calls sharing a ``stroke_id`` merge into one stroke record so a
    drag does not grow ``user.strokes`` per mouse event.  ``touched`` (a set)
    receives every face index whose user delta changed.
    """
    if mode not in ("set", "add"):
        raise ValueError("mode must be 'set' or 'add'")
    channel = _normalize_channel(channel)
    result = layers if inplace else deepcopy(dict(layers))
    count = int(result.get("face_count", 0))
    weights: Dict[int, float] = {}
    for f in faces:
        f = int(f)
        if 0 <= f < count:
            weights[f] = 1.0
    for k, w in (falloff or {}).items():
        k = int(k)
        if 0 <= k < count:
            weights[k] = _clamp(w)
    original_count = len(weights)
    if mirror_map is not None:
        for f, w in list(weights.items()):
            if f < len(mirror_map):
                m = int(mirror_map[f])
                if 0 <= m < count and m not in weights:
                    weights[m] = w
    if not weights:
        return result

    user = result.setdefault("user", {"deltas": {}, "strokes": []})
    user.setdefault("deltas", {})
    targets = user.setdefault("targets", {})
    combined_targets = targets.setdefault("combined", {})
    painted = CHANNELS if channel == "combined" else (channel,)
    for ch in painted:
        user["deltas"][ch] = _str_keyed_table(user["deltas"].get(ch, {}))
        targets[ch] = _str_keyed_table(targets.get(ch, {}))
    user_tables = {ch: user["deltas"].get(ch, {}) for ch in CHANNELS}
    cats = result.get("face_categories") or []
    ai_source = (result.get("ai") or {}).get("deltas") or {}
    ai_deltas = {ch: _str_keyed_table(ai_source.get(ch, {})) for ch in CHANNELS}
    mix = (result.get("ai") or {}).get("channel_mix") or DEFAULT_CHANNEL_MIX
    target = _clamp(value) if mode == "set" else float(value)
    mixes = {ch: max(0.0, float(mix.get(ch, 0.0))) for ch in CHANNELS}
    mmax = max(mixes.values()) or 1.0
    share = {ch: mixes[ch] / mmax for ch in CHANNELS}

    # Hot loop: per-call constants (weights, multipliers) are computed once, and
    # base*mult + ai_delta is cached per face so each composite is one dict lookup.
    base = result["base"]
    mult_cache: Dict[tuple, float] = {}
    fixed_cache: Dict[tuple, float] = {}

    def fixed(ch, f):
        key = (ch, f)
        value_ = fixed_cache.get(key)
        if value_ is None:
            cat = cats[f] if f < len(cats) else ""
            mkey = (cat, ch)
            mult = mult_cache.get(mkey)
            if mult is None:
                mult = mult_cache[mkey] = _multiplier(result, cat, ch)
            value_ = base[ch][f] * mult + _delta_value(ai_deltas[ch], f)
            fixed_cache[key] = value_
        return value_

    def comp(ch, f):
        if str(f) in targets.get(ch, {}):
            return _clamp(targets[ch][str(f)])
        v = fixed(ch, f) + _delta_value(user_tables[ch], f)
        return 0.0 if v < 0.0 else (1.0 if v > 1.0 else v)

    weights_c = _channel_weights(mix)
    wsum = sum(weights_c.values())
    wmax = max(weights_c.values()) if weights_c else 0.0
    active = [(ch, weights_c[ch], min(1.0, weights_c[ch] / wmax)) for ch in CHANNELS
              if wmax > 0.0 and weights_c.get(ch, 0.0) > 0.0]

    def comb(vals):
        if wsum <= 1.0e-12:
            return 0.0
        total = 0.0
        peak = 0.0
        for ch, w, sc in active:
            v = vals[ch]
            total += w * v
            if v * sc > peak:
                peak = v * sc
        return _clamp(0.5 * (total / wsum) + 0.5 * peak)

    def set_value(ch, face_key, value_):
        targets[ch][face_key] = _clamp(value_)
        user_tables[ch].pop(face_key, None)

    for f, w in weights.items():
        if w <= 0.0:
            continue
        key = str(f)
        if channel != "combined":
            cur = comp(channel, f)
            if mode == "set":
                set_value(channel, key, cur + (target - cur) * w)
            else:
                set_value(channel, key, cur + target * w)
            combined_targets.pop(key, None)
            continue
        vals = {ch: comp(ch, f) for ch in CHANNELS}
        cur_c = combined_targets.get(key, comb(vals))
        if mode == "add":
            for ch in CHANNELS:
                if share[ch] > 0:
                    set_value(ch, key, vals[ch] + target * w * share[ch])
            combined_targets[key] = _clamp(cur_c + target * w)
            continue
        goal = cur_c + (target - cur_c) * w
        combined_targets[key] = goal
        for _ in range(12):
            now = comb(vals)
            err = goal - now
            if abs(err) < 5.0e-4:
                break
            moved = False
            for ch in CHANNELS:
                if share[ch] > 0:
                    after_val = _clamp(vals[ch] + err * share[ch])
                    if abs(after_val - vals[ch]) > 1.0e-9:
                        moved = True
                        vals[ch] = after_val
            if not moved:
                break
        for ch in CHANNELS:
            if share[ch] > 0:
                set_value(ch, key, vals[ch])

    labels = result.get("face_labels") or []
    hints = Counter(labels[f] for f in weights if f < len(labels) and labels[f])
    strokes = user.setdefault("strokes", [])
    last = strokes[-1] if strokes else None
    if stroke_id is not None and last is not None and last.get("stroke_id") == stroke_id \
            and last.get("channel") == channel and last.get("mode") == mode:
        last["faces_count"] = int(last.get("faces_count", 0)) + len(weights)
        last["value"] = float(value)
        last["mirror"] = bool(last.get("mirror")) or (mirror_map is not None and len(weights) > original_count)
        if not last.get("label_hint") and hints:
            last["label_hint"] = hints.most_common(1)[0][0]
    else:
        record = {
            "channel": channel,
            "faces_count": len(weights),
            "value": float(value),
            "mode": mode,
            "mirror": mirror_map is not None and len(weights) > original_count,
            "label_hint": hints.most_common(1)[0][0] if hints else "",
        }
        if stroke_id is not None:
            record["stroke_id"] = stroke_id
        strokes.append(record)
    if touched is not None:
        touched.update(weights)
    return result


def composite_faces(layers: Mapping[str, Any], faces: Iterable[int]) -> Dict[str, Dict[int, float]]:
    """``composite`` restricted to ``faces``: ``{channel: {face: value}}`` (incremental redraws)."""
    count = int(layers.get("face_count", 0))
    cats = layers.get("face_categories") or []
    ai_source = (layers.get("ai") or {}).get("deltas") or {}
    user_source = (layers.get("user") or {}).get("deltas") or {}
    targets = (layers.get("user") or {}).get("targets") or {}
    wanted = [int(f) for f in faces if 0 <= int(f) < count]
    out: Dict[str, Dict[int, float]] = {}
    for ch in CHANNELS:
        ai_table = _str_keyed_table(ai_source.get(ch, {}))
        user_table = _str_keyed_table(user_source.get(ch, {}))
        channel_targets = _str_keyed_table(targets.get(ch, {}))
        out[ch] = {f: _composite_face(layers, ch, f, ai_table, user_table, channel_targets, cats)
                   for f in wanted}
    return out


def _add_delta(table: Dict[str, float], face: int, amount: float) -> None:
    key = str(face)
    table[key] = table.get(key, 0.0) + float(amount)


def to_semantic_map(
    layers: Mapping[str, Any],
    region_assignments: Iterable[Mapping[str, Any]] = (),
    unresolved: Iterable[str] = (),
) -> Dict[str, Any]:
    """Legacy ``map_builder.build_face_map`` shaped dict plus ``combined``.

    ``manual_overrides`` lists ``{"channel","face"(int),"value"}`` for every
    face carrying a user delta, ``value`` being the final composite value.
    """
    channels = composite(layers)
    count = int(layers.get("face_count", 0))
    overrides = []
    user = layers.get("user") or {}
    user_deltas = user.get("deltas") or {}
    targets = user.get("targets") or {}
    for channel in CHANNELS:
        deltas = _normalized_delta_table(user_deltas.get(channel, {}))
        faces = {k for k, v in deltas.items() if abs(v) > 1.0e-9} | set(
            _normalized_delta_table(targets.get(channel, {})))
        for key in sorted(faces, key=int):
            face = int(key)
            if 0 <= face < count:
                overrides.append({"channel": channel, "face": face, "value": channels[channel][face]})
    mix = (layers.get("ai") or {}).get("channel_mix") or DEFAULT_CHANNEL_MIX
    return {
        "face_count": count,
        "channels": channels,
        "channel_summaries": {ch: _summary(vals) for ch, vals in channels.items()},
        "region_assignments": [dict(item) for item in region_assignments],
        "manual_overrides": overrides,
        "unresolved_region_ids": sorted(str(item) for item in unresolved if item),
        "combined": combined_map(layers, channels, mix),
        "combined_overrides": dict(targets.get("combined") or {}),
        "layers_version": LAYERS_VERSION,
    }


def user_delta_summary(layers: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Group user deltas by (label, category, side, channel); mean delta, face count."""
    labels = layers.get("face_labels") or []
    cats = layers.get("face_categories") or []
    sides = layers.get("face_sides") or []
    groups: Dict[tuple, List[float]] = {}
    user_deltas = (layers.get("user") or {}).get("deltas") or {}
    targets = (layers.get("user") or {}).get("targets") or {}
    automatic = composite(dict(layers, user={}))
    for channel in CHANNELS:
        deltas = _normalized_delta_table(user_deltas.get(channel, {}))
        for key, value in _normalized_delta_table(targets.get(channel, {})).items():
            if 0 <= int(key) < len(automatic[channel]):
                deltas[key] = value - automatic[channel][int(key)]
        for key, delta in deltas.items():
            f = int(key)
            if abs(delta) <= 1.0e-6 or not 0 <= f < len(labels):
                continue
            ident = (labels[f], cats[f] if f < len(cats) else "", sides[f] if f < len(sides) else "center",
                     channel)
            groups.setdefault(ident, []).append(delta)
    rows = [
        {"label": k[0], "category": k[1], "side": k[2], "channel": k[3],
         "mean_delta": sum(v) / len(v), "faces": len(v)}
        for k, v in groups.items()
    ]
    rows.sort(key=lambda r: (-abs(r["mean_delta"]) * r["faces"], r["label"], r["channel"]))
    return rows


def apply_suggestions(layers: Mapping[str, Any], suggestions: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    """Add each suggestion's ``delta`` to ``ai.deltas`` on all faces labelled ``target_label``.

    Suggestions whose ``id`` is already in ``ai.accepted`` are skipped (idempotent).
    ``channel`` may be ``"combined"`` (spread by channel_mix) or a short name
    (``"silhouette"``).  AI delta per face is clamped to [-1, 1].
    """
    result = deepcopy(dict(layers))
    ai = result.setdefault("ai", {})
    ai.setdefault("accepted", [])
    ai.setdefault("deltas", {})
    for ch in CHANNELS:
        ai["deltas"][ch] = _normalized_delta_table(ai["deltas"].get(ch, {}))
    seen = {str(item.get("id")) for item in ai["accepted"] if item.get("id")}
    labels = result.get("face_labels") or []
    mix = ai.get("channel_mix") or DEFAULT_CHANNEL_MIX
    for suggestion in suggestions:
        sid = suggestion.get("id")
        if sid is not None and str(sid) in seen:
            continue
        try:
            channel = _normalize_channel(suggestion.get("channel", ""))
        except ValueError:
            continue
        target = suggestion.get("target_label")
        delta = float(suggestion.get("delta", 0.0))
        faces = [i for i, label in enumerate(labels) if label == target]
        if not faces:
            continue
        if channel == "combined":
            mmax = max([max(0.0, float(mix.get(ch, 0.0))) for ch in CHANNELS] or [1.0]) or 1.0
            shares = {ch: max(0.0, float(mix.get(ch, 0.0))) / mmax for ch in CHANNELS}
        else:
            shares = {channel: 1.0}
        for ch, share in shares.items():
            if share <= 0.0:
                continue
            table = ai["deltas"][ch]
            for f in faces:
                table[str(f)] = _clamp(table.get(str(f), 0.0) + delta * share, -1.0, 1.0)
        entry = dict(suggestion)
        entry["faces"] = len(faces)
        ai["accepted"].append(entry)
        if sid is not None:
            seen.add(str(sid))
    for ch in CHANNELS:
        ai["deltas"][ch] = {k: v for k, v in ai["deltas"][ch].items() if abs(v) > 1.0e-9}
    return result
