# -*- coding: utf-8 -*-
"""Local, reproducible image and numeric evidence for an approved LOD run."""
from __future__ import annotations

import hashlib
import json
import statistics
from collections import defaultdict
from pathlib import Path

from .semantic import importance_layers, landmarks, part_render, part_workflow

VIEWS = part_render.THREE_VIEW_NAMES
SIZE = 224


def digest(data):
    encoded = json.dumps(data, separators=(",", ":"), sort_keys=True, allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def distribution(values, *, limits=(0.0, 1.0)):
    low, high = limits
    width = (high - low) / 10
    bounds = [low + i * width for i in range(11)]
    bins = [0] * 12
    for value in values:
        index = 0 if value < low else 11 if value > high else 1 + min(9, int((value - low) / width))
        bins[index] += 1
    return {
        "count": len(values), "min": min(values, default=None), "max": max(values, default=None),
        "mean": statistics.fmean(values) if values else None,
        "stddev": statistics.pstdev(values) if values else None,
        "sha256": digest(values), "histogram_edges": bounds, "histogram_counts": bins,
    }


def _write_json(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    temporary.replace(path)


def _sheet(path, images):
    width, height, pixels = part_render.grid(images, SIZE, columns=len(images))
    path.write_bytes(part_render.encode_png(width, height, pixels))


def _heatmap(path, buffers, values):
    # Use the same unshaded [0,1] palette in every pass and camera.
    colours = [landmarks.heatmap_rgb(value) for value in values]
    _sheet(path, [[colours[f] if f >= 0 else (32, 35, 40) for f in b["face_ids"]] for b in buffers])


def _mesh_images(folder, label, buffers):
    _sheet(folder / (label + ".png"), [
        [(30, 33, 39) if face < 0 else tuple(round(c * shade) for c in (210, 221, 235))
         for face, shade in zip(buf["face_ids"], buf["shade"])] for buf in buffers
    ])
    wires = []
    for buf in buffers:
        ids = buf["face_ids"]
        wires.append([
            (30, 33, 39) if face < 0 else (205, 215, 230) if (
                (i % SIZE and ids[i-1] != face) or (i >= SIZE and ids[i-SIZE] != face)
            ) else (65, 72, 86)
            for i, face in enumerate(ids)
        ])
    _sheet(folder / (label + "-wire.png"), wires)


def _stage(data, labels, *, limits=(0.0, 1.0)):
    summary = {}
    for name, values in data.items():
        by_region = defaultdict(list)
        for label, value in zip(labels, values):
            by_region[label].append(value)
        summary[name] = {
            "all": distribution(values, limits=limits),
            "regions": {label: distribution(samples, limits=limits) for label, samples in sorted(by_region.items())},
        }
    return summary


def _component_labels(labels, adjacency, count):
    votes = [defaultdict(int) for _ in range(count)]
    for index, face_label in enumerate(labels):
        for component in adjacency[index]:
            votes[component][face_label] += 1
    return [max(candidates, key=lambda label: (candidates[label], label)) if candidates else "unassigned"
            for candidates in votes]


def _source_artifacts(folder, source, semantic):
    mesh = part_workflow.mesh_data(source)
    frame = part_render.world_frame(mesh["vertices"], up_axis=part_workflow.scene_up_axis())
    buffers = part_render.render_views(mesh["vertices"], mesh["polygons"], frame, VIEWS, SIZE)
    _mesh_images(folder, "source", buffers)
    contract = semantic.get("region_contract") or {}
    labels = contract.get("face_region") or []
    if len(labels) == len(mesh["polygons"]):
        regions = list(dict.fromkeys(labels))
        indices = {name: i for i, name in enumerate(regions)}
        _sheet(folder / "regions.png", [
            part_render.colourise(buf, [indices[label] for label in labels], part_render.palette(len(indices)))
            for buf in buffers
        ])
    layers = semantic.get("importance_layers") or {}
    face_map = semantic.get("semantic_map") or {}
    stages = {"final": dict(face_map.get("channels") or {})}
    if face_map.get("combined"):
        stages["final"]["combined"] = face_map["combined"]
    if layers:
        base = layers["base"]
        mix = (layers.get("ai") or {}).get("channel_mix") or importance_layers.DEFAULT_CHANNEL_MIX
        ai = importance_layers.composite(dict(layers, user={}))
        stages["base"] = dict(base, combined=importance_layers.combined(base, mix))
        stages["ai"] = dict(ai, combined=importance_layers.combined(ai, mix))
        stages["paint_delta"] = {
            name: [final - auto for final, auto in zip(values, stages["ai"][name])]
            for name, values in stages["final"].items()
        }
    for stage, channels in stages.items():
        if stage != "paint_delta":
            for channel, values in channels.items():
                if len(values) == len(mesh["polygons"]):
                    _heatmap(folder / (stage + "-" + channel + ".png"), buffers, values)
    projection = face_map.get("component_projection") or {}
    component_labels = {
        "vertex": _component_labels(labels, mesh["polygons"], len(mesh["vertices"])),
        "edge": _component_labels(labels, mesh["face_edges"], mesh["edge_count"]),
    }
    _write_json(folder / "source.json", {
        "node": source, "mesh": mesh, "mesh_sha256": digest(mesh),
        "frame": frame, "span": buffers[0]["span"], "views": VIEWS, "image_size": SIZE,
        "region_ids": labels, "face_values": stages, "face_statistics": {
            stage: _stage(channels, labels) for stage, channels in stages.items() if stage != "paint_delta"
        },
        "paint_delta_statistics": _stage(stages.get("paint_delta", {}), labels, limits=(-1.0, 1.0)),
        "manual_overrides": face_map.get("manual_overrides", []),
        "combined_overrides": face_map.get("combined_overrides", {}),
        "component_projection": projection,
        "component_region_ids": component_labels,
        "component_statistics": {
            component: _stage({channel: values.get(component + "_values") or []
                               for channel, values in projection.items()}, region_ids)
            for component, region_ids in component_labels.items()
        },
        "missing_projection_channels": [c for c in stages["final"] if c not in projection and c != "combined"],
        "importance_info": semantic.get("importance_info"),
    })
    return mesh, frame, buffers, component_labels["vertex"]


def _vertex_heatmap(path, buffers, polygons, values):
    if values and polygons and max(max(face) for face in polygons if face) < len(values):
        _heatmap(path, buffers, [statistics.fmean(values[v] for v in face) for face in polygons])


def _lod_artifacts(folder, stem, lod, progressive, source, frame, source_buffers, vertex_labels):
    target = part_workflow.mesh_data(lod["selected_node"])
    buffers = part_render.render_views(target["vertices"], target["polygons"], frame, VIEWS,
                                      SIZE, span=source_buffers[0]["span"])
    _mesh_images(folder, stem, buffers)
    reducer = lod.get("reducer") or {}
    weights = reducer.get("input_vertex_weights") or []
    channels = progressive.get("input_vertex_channels") or {}
    effective = progressive.get("channel_weights") or {}
    if channels:
        # QEM uses max(endpoint) per channel. This vertex preview shows the
        # weighted average at each vertex before edge costs are computed.
        total = sum(effective.values()) or 1.0
        weights = [sum(effective.get(ch, 0.0) * val for ch, val in zip(channels, row)) / total
                   for row in zip(*channels.values())]
    if len(weights) == len(source["vertices"]):
        _vertex_heatmap(folder / (stem + "-reducer-weights.png"), source_buffers, source["polygons"], weights)
    stage2 = reducer.get("stage2_reducer") or {}
    geometry = stage2.get("input_geometry")
    if geometry:
        stage_buffers = part_render.render_views(geometry["vertices"], geometry["faces"], frame,
                                                VIEWS, SIZE, span=source_buffers[0]["span"])
        _vertex_heatmap(folder / (stem + "-stage2-reducer-weights.png"), stage_buffers, geometry["faces"],
                        stage2["input_vertex_weights"])
    silhouettes = {}
    for view, before, after in zip(VIEWS, source_buffers, buffers):
        pairs = [(a >= 0, b >= 0) for a, b in zip(before["face_ids"], after["face_ids"])]
        union = sum(a or b for a, b in pairs)
        silhouettes[view] = sum(a and b for a, b in pairs) / union if union else None
    _write_json(folder / (stem + ".json"), {
        "node": lod["selected_node"], "mesh": target, "mesh_sha256": digest(target),
        "geometry_sha256": digest(target["vertices"]), "topology_sha256": digest(target["polygons"]),
        "silhouette_iou": silhouettes, "reducer": reducer,
        "reducer_weight_statistics": _stage({"weights": weights}, vertex_labels)["weights"],
        "reducer_channel_statistics": _stage(channels, vertex_labels),
        "stage2_weight_statistics": distribution(stage2.get("input_vertex_weights") or []),
    })


def save(folder: Path, output, semantic_reports):
    """Write evidence per source. A failed preview does not discard a generated LOD."""
    folder.mkdir(parents=True, exist_ok=False)
    errors = []
    contexts = {}
    for index, mesh in enumerate(output.get("meshes") or []):
        source = mesh["source"]
        if source not in contexts:
            target_dir = folder / str(index + 1)
            target_dir.mkdir()
            try:
                context = _source_artifacts(target_dir, source, semantic_reports.get(source) or {})
                contexts[source] = (target_dir, context)
            except Exception as exc:
                errors.append(f"{source}: {type(exc).__name__}: {exc}")
                contexts[source] = None
        if contexts[source] is None:
            continue
        target_dir, context = contexts[source]
        progressive = mesh.get("progressive_data") or {}
        method = mesh.get("method") or "lod"
        if progressive:
            _write_json(target_dir / (method + "-progressive.json"), progressive)
        for lod in mesh.get("lods") or []:
            try:
                _lod_artifacts(target_dir, f"{method}-lod{lod['level']}", lod, progressive, *context)
            except Exception as exc:
                errors.append(f"{lod.get('selected_node')}: {type(exc).__name__}: {exc}")
    _write_json(folder / "index.json", {
        "sources": {source: item[0].name for source, item in contexts.items() if item is not None},
        "errors": errors, "views": VIEWS, "weight_color_scale": [0, 1],
    })
    return errors
