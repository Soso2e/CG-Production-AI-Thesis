# -*- coding: utf-8 -*-
"""3面図ランドマーク（Mixamo風部位指定）とピクセル逆投影・ブラシ選択（pure Python）."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import contract

HUMANOID_PRESETS: Tuple[Dict[str, Any], ...] = (
    {
        "key": "head",
        "label": "顔・頭",
        "category": "head",
        "side": "center",
        "protection_policy": "preserve_shape",
        "importance": 0.95,
        "color": (235, 75, 75),
    },
    {
        "key": "torso",
        "label": "胸・胴体",
        "category": "torso",
        "side": "center",
        "protection_policy": "balanced",
        "importance": 0.65,
        "color": (235, 160, 50),
    },
    {
        "key": "left_hand",
        "label": "左手",
        "category": "hand",
        "side": "left",
        "protection_policy": "preserve_silhouette",
        "importance": 0.85,
        "color": (70, 175, 240),
    },
    {
        "key": "right_hand",
        "label": "右手",
        "category": "hand",
        "side": "right",
        "protection_policy": "preserve_silhouette",
        "importance": 0.85,
        "color": (70, 210, 180),
    },
    {
        "key": "left_foot",
        "label": "左足",
        "category": "foot",
        "side": "left",
        "protection_policy": "preserve_silhouette",
        "importance": 0.75,
        "color": (135, 120, 235),
    },
    {
        "key": "right_foot",
        "label": "右足",
        "category": "foot",
        "side": "right",
        "protection_policy": "preserve_silhouette",
        "importance": 0.75,
        "color": (195, 110, 235),
    },
    {
        "key": "weapon_or_prop",
        "label": "武器・装飾",
        "category": "weapon_or_prop",
        "side": "unknown",
        "protection_policy": "preserve_silhouette",
        "importance": 0.90,
        "color": (235, 215, 70),
    },
)


def pick_face_at_pixel(
    buffer: Mapping[str, Any],
    x: int,
    y: int,
    search_radius: int = 4,
) -> int:
    """ラスタライズバッファの指定ピクセル（または近傍）にある Face ID を返す.

    Args:
        buffer: ``part_render.rasterize()`` の戻り値辞書。
        x: 画像 X 座標。
        y: 画像 Y 座標。
        search_radius: クリック位置が背景だった場合に探索する半径（ピクセル）。

    Returns:
        int: 見つかった Face ID。範囲外または背景のみなら ``-1``。
    """
    size = int(buffer["size"])
    face_ids = buffer["face_ids"]
    if not (0 <= x < size and 0 <= y < size):
        return -1
    direct = int(face_ids[y * size + x])
    if direct >= 0:
        return direct

    best_face = -1
    best_dist_sq = math.inf
    for dy in range(-search_radius, search_radius + 1):
        py = y + dy
        if not (0 <= py < size):
            continue
        for dx in range(-search_radius, search_radius + 1):
            px = x + dx
            if not (0 <= px < size):
                continue
            dist_sq = dx * dx + dy * dy
            if dist_sq > search_radius * search_radius or dist_sq >= best_dist_sq:
                continue
            face = int(face_ids[py * size + px])
            if face >= 0:
                best_face = face
                best_dist_sq = dist_sq
    return best_face


def pick_faces_in_brush(
    buffer: Mapping[str, Any],
    cx: int,
    cy: int,
    radius_px: int,
) -> List[int]:
    """ブラシ円内に含まれる可視 Face ID 一覧を返す.

    Args:
        buffer: ``part_render.rasterize()`` の戻り値辞書。
        cx: ブラシ中心 X 座標。
        cy: ブラシ中心 Y 座標。
        radius_px: ブラシ半径（ピクセル）。

    Returns:
        List[int]: ソート済みの重複なし Face ID リスト。
    """
    size = int(buffer["size"])
    face_ids = buffer["face_ids"]
    radius = max(1, int(radius_px))
    r_sq = radius * radius
    y0 = max(0, cy - radius)
    y1 = min(size - 1, cy + radius)
    x0 = max(0, cx - radius)
    x1 = min(size - 1, cx + radius)
    found = set()
    for y in range(y0, y1 + 1):
        dy_sq = (y - cy) * (y - cy)
        row_offset = y * size
        for x in range(x0, x1 + 1):
            if (x - cx) * (x - cx) + dy_sq <= r_sq:
                face = int(face_ids[row_offset + x])
                if face >= 0:
                    found.add(face)
    return sorted(found)


def heatmap_rgb(value: float) -> Tuple[int, int, int]:
    """重要度 ``0.0..1.0`` を青→緑→黄→赤のヒートマップ RGB に変換する.

    Args:
        value: 重要度値（0.0〜1.0）。

    Returns:
        Tuple[int, int, int]: ``(r, g, b)`` タプル（各 0〜255）。
    """
    v = max(0.0, min(1.0, float(value)))
    if v < 0.33:
        t = v / 0.33
        return (int(50 * (1.0 - t) + 55 * t), int(110 * (1.0 - t) + 195 * t), int(235 * (1.0 - t) + 120 * t))
    if v < 0.67:
        t = (v - 0.33) / 0.34
        return (int(55 * (1.0 - t) + 240 * t), int(195 * (1.0 - t) + 210 * t), int(120 * (1.0 - t) + 55 * t))
    t = (v - 0.67) / 0.33
    return (int(240 * (1.0 - t) + 235 * t), int(210 * (1.0 - t) + 65 * t), int(55 * (1.0 - t) + 55 * t))


def colourise_heatmap(
    buffer: Mapping[str, Any],
    face_values: Sequence[float],
) -> List[List[int]]:
    """単一視点バッファを重要度ヒートマップで着色した RGB リストを返す.

    Args:
        buffer: ``part_render.rasterize()`` の戻り値辞書。
        face_values: Face インデックス順の重要度配列（0.0〜1.0）。

    Returns:
        List[List[int]]: ``size * size`` の RGB ピクセルリスト。
    """
    size = int(buffer["size"])
    rgb = [[32, 35, 40] for _ in range(size * size)]
    face_count = len(face_values)
    for slot, face in enumerate(buffer["face_ids"]):
        if face < 0:
            continue
        val = float(face_values[face]) if face < face_count else 0.5
        r, g, b = heatmap_rgb(val)
        shade = float(buffer["shade"][slot])
        rgb[slot] = [int(r * shade), int(g * shade), int(b * shade)]
    return rgb


def diverging_rgb(delta: float, scale: float = 0.5) -> Tuple[int, int, int]:
    """差分値 (-scale..+scale) を 青(負) - 灰(0) - 赤(正) の RGB に変換する."""
    scale = max(1.0e-6, float(scale))
    v = max(-1.0, min(1.0, float(delta) / scale))
    gray = (92, 96, 104)
    target = (235, 70, 60) if v >= 0 else (60, 110, 235)
    t = abs(v)
    return tuple(int(gray[i] * (1.0 - t) + target[i] * t) for i in range(3))  # type: ignore[return-value]


def colourise_diverging(
    buffer: Mapping[str, Any],
    face_values: Sequence[float],
    scale: float = 0.5,
) -> List[List[int]]:
    """``colourise_heatmap`` の差分版 (青=負 / 赤=正)。 ``scale`` で最大色に達する差分量を指定."""
    size = int(buffer["size"])
    rgb = [[32, 35, 40] for _ in range(size * size)]
    face_count = len(face_values)
    for slot, face in enumerate(buffer["face_ids"]):
        if face < 0:
            continue
        val = float(face_values[face]) if face < face_count else 0.0
        r, g, b = diverging_rgb(val, scale)
        shade = float(buffer["shade"][slot])
        rgb[slot] = [int(r * shade), int(g * shade), int(b * shade)]
    return rgb


def attach_landmarks_to_regions(
    landmarks: Sequence[Mapping[str, Any]],
    face_region: Sequence[str],
    region_ids: Optional[Sequence[str]] = None,
) -> List[Dict[str, Any]]:
    """ランドマークの Face ID から自動分割 Region ID と画像内番号を紐付ける.

    Args:
        landmarks: ユーザーが 3面図上に配置したランドマーク辞書列。
        face_region: Face ID から Region ID への配列。
        region_ids: Region ID の表示順配列（省略可）。

    Returns:
        List[Dict[str, Any]]: ``region_id``・``number_in_image`` を補完したランドマーク一覧。
    """
    region_index = {rid: idx for idx, rid in enumerate(region_ids or ())}
    face_count = len(face_region)
    enriched: List[Dict[str, Any]] = []
    for idx, item in enumerate(landmarks):
        face_id = int(item.get("face_id", -1))
        region_id = str(item.get("region_id", ""))
        if 0 <= face_id < face_count:
            region_id = str(face_region[face_id])
        category = str(item.get("category", "custom"))
        if category not in contract.CATEGORIES:
            category = "custom"
        side = str(item.get("side", "unknown"))
        if side not in contract.SIDES:
            side = "unknown"
        policy = str(item.get("protection_policy", "preserve_silhouette"))
        if policy not in contract.POLICIES:
            policy = "preserve_silhouette"
        entry = {
            "pin_number": idx + 1,
            "label": str(item.get("label", "")).strip() or category,
            "category": category,
            "side": side,
            "protection_policy": policy,
            "importance": contract.clamp01(item.get("importance"), 0.85),
            "view": str(item.get("view", "pca_front")),
            "x": float(item.get("x", 0.0)),
            "y": float(item.get("y", 0.0)),
            "face_id": face_id,
            "region_id": region_id,
            "color": list(item.get("color") or (235, 75, 75)),
        }
        if item.get("key"):
            entry["key"] = str(item["key"])
        if region_id in region_index:
            entry["region_number_in_image"] = region_index[region_id]
        enriched.append(entry)
    return enriched


def markers_by_view(landmarks: Sequence[Mapping[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """ランドマーク一覧を視点名ごとの描画マーカー辞書へまとめる.

    Args:
        landmarks: ランドマーク辞書列。

    Returns:
        Dict[str, List[Dict[str, Any]]]: 視点名 -> マーカー辞書リスト。
    """
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for idx, item in enumerate(landmarks):
        view = str(item.get("view", ""))
        if not view:
            continue
        grouped.setdefault(view, []).append({
            "x": float(item.get("x", -1)),
            "y": float(item.get("y", -1)),
            "number": str(item.get("pin_number", idx + 1)),
            "color": list(item.get("color") or (235, 75, 75)),
        })
    return grouped


def apply_landmarks_to_fallback(
    document: Dict[str, Any],
    landmarks: Sequence[Mapping[str, Any]],
) -> int:
    """AI 未使用（fallback）時にもユーザー配置ランドマークを該当部位へ反映する.

    Args:
        document: Region Contract ドキュメント（インプレース更新）。
        landmarks: ``region_id`` が紐付いたランドマーク列。

    Returns:
        int: ランドマークにより更新された部位数。
    """
    lookup = contract.region_lookup(document)
    applied = 0
    for item in landmarks:
        region_id = str(item.get("region_id", ""))
        region = lookup.get(region_id)
        if not region or not region.get("partition"):
            continue
        semantic = dict(region.get("semantic") or contract.default_semantic())
        semantic["label"] = str(item.get("label") or semantic["label"])[:80]
        category = str(item.get("category", "custom"))
        semantic["category"] = category if category in contract.CATEGORIES else "custom"
        side = str(item.get("side", "unknown"))
        semantic["side"] = side if side in contract.SIDES else "unknown"
        policy = str(item.get("protection_policy", "preserve_silhouette"))
        semantic["protection_policy"] = policy if policy in contract.POLICIES else "preserve_silhouette"
        imp = contract.clamp01(item.get("importance"), 0.85)
        importance = dict(semantic.get("importance") or {c: 0.5 for c in contract.CHANNELS})
        importance["semantic_importance"] = max(float(importance.get("semantic_importance", 0.5)), imp)
        importance["silhouette_importance"] = max(float(importance.get("silhouette_importance", 0.5)), imp)
        semantic["importance"] = importance
        semantic["confidence"] = 1.0
        semantic["label_source"] = "user"
        semantic["rationale"] = "user landmark pin: %s" % semantic["label"]
        region["semantic"] = semantic
        applied += 1
    return applied
