# -*- coding: utf-8 -*-
"""指定箇所フロー: 画像を撮る → AIが広げ方を決める → ぼかして塗る → 画像でAIが甘めに確認 (純粋 Python)。"""
from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from . import ai_director, focus_paint, geometry_channels, importance_layers, landmarks, part_render

VIEWS = ("pca_front", "pca_side_a", "pca_back")
IMAGE_SIZE = 384
MAX_REVIEWS = 2

SYSTEM = (
    "You are a technical artist preparing an importance map for polygon reduction (LOD). "
    "The image shows front, side and back views. Numbered markers are areas the artist wants to keep detailed. "
    "Higher importance keeps more polygons and edge loops. The numbers refer to the area ids in the JSON. "
    "radius is the falloff distance as a fraction of the model's bounding box diagonal. Output JSON only."
)


def _object(properties):
    return {"type": "object", "additionalProperties": False, "properties": properties,
            "required": list(properties)}


def _area_schema(ids):
    return {"type": "array", "items": _object({
        "id": {"type": "integer", "enum": ids},
        "radius": {"type": "number", "minimum": focus_paint.RADIUS_MIN, "maximum": focus_paint.RADIUS_MAX},
        "strength": {"type": "number", "minimum": 0.3, "maximum": 1.0},
        "reason": {"type": "string"},
    })}


def render_sheet(mesh_data, areas, values=None, up_axis=(0.0, 1.0, 0.0), size: int = IMAGE_SIZE) -> bytes:
    """3面図 PNG。``values`` があればヒートマップ (青=低い → 赤=高い)、なければ陰影のみ。"""
    vertices, polygons = mesh_data["vertices"], mesh_data["polygons"]
    frame = part_render.world_frame(vertices, up_axis)
    images = []
    for buf in part_render.render_views(vertices, polygons, frame, VIEWS, size):
        rgb = []
        for slot, face in enumerate(buf["face_ids"]):
            if face < 0:
                rgb.append([245, 245, 245])
                continue
            colour = (200, 205, 215) if values is None else landmarks.heatmap_rgb(values[face])
            rgb.append([int(c * buf["shade"][slot]) for c in colour])
        right, up, _ = part_render.view_basis(frame, buf["view"])
        scale = size / buf["span"]
        markers = []
        for area in areas:
            seeds = area["seeds"]
            visible = set(seeds).intersection(buf["face_ids"])
            if not visible:
                continue
            points = [vertices[i] for f in visible for i in polygons[f]]
            d = [sum(p[a] for p in points) / len(points) - frame["origin"][a] for a in range(3)]
            markers.append({"x": size / 2.0 + sum(d[a] * right[a] for a in range(3)) * scale,
                            "y": size / 2.0 - sum(d[a] * up[a] for a in range(3)) * scale,
                            "number": area["id"]})
        part_render.draw_markers(rgb, size, markers)
        images.append(rgb)
    width, height, canvas = part_render.grid(images, size, columns=len(images))
    return part_render.encode_png(width, height, canvas)


def _describe(mesh_data, areas, intent) -> str:
    diag = focus_paint.diagonal(mesh_data["vertices"])
    return json.dumps({
        "production_intent": str(intent or "").strip(),
        "face_count": len(mesh_data["polygons"]),
        "areas": [{
            "id": a["id"], "kind": a["kind"], "label": a["label"], "seed_faces": len(a["seeds"]),
            "position_over_diagonal": [round(c / diag, 3) for c in geometry_channels._centroid(
                mesh_data["vertices"], mesh_data["polygons"][a["seeds"][0]])],
            "radius": round(a["radius"], 3), "strength": round(a["strength"], 2),
        } for a in areas],
    }, ensure_ascii=False)


def _parse_areas(raw: Mapping[str, Any], key: str, ids) -> List[Dict[str, Any]]:
    items = raw.get(key)
    if not isinstance(items, list):
        raise ValueError("%sがlistではありません" % key)
    out = []
    for item in items:
        if not isinstance(item, Mapping) or item.get("id") not in ids:
            continue
        radius = ai_director._num(item.get("radius"))
        strength = ai_director._num(item.get("strength"))
        if radius is None or strength is None:
            continue
        out.append({"id": item["id"],
                    "radius": ai_director._clamp(radius, focus_paint.RADIUS_MIN, focus_paint.RADIUS_MAX),
                    "strength": ai_director._clamp(strength, 0.3, 1.0),
                    "reason": str(item.get("reason", ""))[:200]})
    return out


def _merge(areas, changes):
    table = {c["id"]: c for c in changes}
    return [dict(a, **table.get(a["id"], {})) for a in areas]


def plan(mesh_data, areas, intent, ai_settings, image, client=None) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    ids = [a["id"] for a in areas]

    def parse(raw):
        changes = _parse_areas(raw, "areas", ids)
        if not changes:
            raise ValueError("有効なエリア指定がありません")
        return {"areas": changes}

    text = ("Decide radius and strength for every area. Joints need enough radius to keep the surrounding "
            "edge loops that bend; small features need a small radius.\n" + _describe(mesh_data, areas, intent))
    payload, meta = ai_director._call_ai(ai_settings, client, "focus_plan", _object({"areas": _area_schema(ids)}),
                                         SYSTEM, text, [image], parse)
    return (_merge(areas, payload["areas"]) if payload else areas), meta


def review(mesh_data, areas, intent, ai_settings, image, client=None):
    """戻り値 ``(payload | None, meta)``。payload は ``{"acceptable", "comment", "areas"}``。"""
    ids = [a["id"] for a in areas]

    def parse(raw):
        if not isinstance(raw.get("acceptable"), bool):
            raise ValueError("acceptableがありません")
        return {"acceptable": raw["acceptable"], "comment": str(raw.get("comment", ""))[:300],
                "areas": _parse_areas(raw, "areas", ids)}

    schema = _object({"acceptable": {"type": "boolean"}, "comment": {"type": "string"},
                      "areas": _area_schema(ids)})
    text = ("This is the resulting heatmap (red = kept, blue = reduced). Review it leniently: accept unless a "
            "marked area is clearly too narrow, too wide or too weak. When acceptable, return an empty areas list. "
            "Write comment in Japanese.\n" + _describe(mesh_data, areas, intent))
    return ai_director._call_ai(ai_settings, client, "focus_review", schema, SYSTEM, text, [image], parse)


def run(mesh_data, pins, seeds, intent, ai_settings, up_axis=(0.0, 1.0, 0.0), client=None,
        progress: Optional[Callable[[str], None]] = None) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """戻り値 ``(layers, info)``。AI が失敗しても既定の広げ方で必ず塗り、理由を info に残す。"""
    say = progress or (lambda _text: None)
    areas = focus_paint.build_areas(mesh_data, pins, seeds, up_axis)
    if not areas:
        raise ValueError("大事にしたい場所をピンか塗りで指定してください。")
    say("指定箇所 %d件の画像を撮影中…" % len(areas))
    silhouette = geometry_channels.silhouette_channel(mesh_data["vertices"], mesh_data["polygons"], up_axis)
    say("AIが広げ方を判断中…")
    areas, meta = plan(mesh_data, areas, intent, ai_settings,
                       render_sheet(mesh_data, areas, up_axis=up_axis), client)
    info = {"mode": meta["mode"], "model": meta["model"], "route": meta.get("route", ""),
            "reason": meta["reason"], "reviews": 0, "review": ""}
    say("指定箇所をぼかして塗っています…")
    layers = focus_paint.build_layers(mesh_data, areas, up_axis, silhouette)
    if meta["mode"] != "ai":
        info["review"] = "AIが使えないため確認していません"
    elif info["route"] != "vlm":
        info["review"] = "画像を読めるモデルがないため確認していません"
    else:
        for attempt in range(MAX_REVIEWS):
            say("塗り結果の画像をAIが確認中 (%d/%d)…" % (attempt + 1, MAX_REVIEWS))
            combined = importance_layers.combined(importance_layers.composite(layers), layers["ai"]["channel_mix"])
            result, meta = review(mesh_data, areas, intent, ai_settings,
                                  render_sheet(mesh_data, areas, combined, up_axis), client)
            if result is None or meta.get("route") != "vlm":
                info["review"] = "画像の確認に失敗: %s" % (meta["reason"] or "画像を読めるモデルが応答しません")
                break
            info["reviews"] = attempt + 1
            info["review"] = result["comment"]
            if result["acceptable"] or not result["areas"]:
                break
            areas = _merge(areas, result["areas"])
            layers = focus_paint.build_layers(mesh_data, areas, up_axis, silhouette)
    info["areas"] = [{k: a[k] for k in ("id", "label", "radius", "strength")} for a in areas]
    return layers, info
