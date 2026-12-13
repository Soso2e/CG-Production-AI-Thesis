# -*- coding: utf-8 -*-
"""Per-region LOD quality: local-scale shape error, silhouette, thickness, loss.

Why: whole-mesh averages hide a collapsed arm (small area, tiny share of the
average). Every partition region of the region contract is measured on its
own scale (its median diameter) and the overall score is dominated by the
worst important region.

Measurement (Maya): sampled source face centroids -> closest point on the LOD
(shape/coverage); inward rays on source and LOD (thickness/cross-section);
LOD faces -> nearest source face -> region (triangle retention, holes); the
same PCA-frame raster as the region preview for per-region silhouette IoU.
Scoring and aggregation are pure Python. Numbers are sampled approximations,
not certificates; pose/skin deformation is not measured.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence

try:
    from .semantic import contract, part_render
except (ImportError, ValueError):
    from semantic import contract, part_render  # type: ignore

THRESHOLDS = {
    "error_zero_score": 0.15,      # mean error / local diameter at which the shape term hits 0
    "p95_zero_score": 0.40,
    "lost_coverage": 0.50,         # < 50% of samples within 0.1 diameter -> lost
    "lost_thickness": 0.35,        # cross-section collapsed below 35%
    "lost_silhouette_iou": 0.25,
    "important": 0.5,
    "lost_cap": 40.0,
    "warn_region_score": 60.0,
}
WEIGHTS = {"shape": 0.25, "shape_p95": 0.15, "thickness": 0.20, "silhouette": 0.25, "coverage": 0.15}


def _ramp(value: Optional[float], low: float, high: float) -> Optional[float]:
    if value is None:
        return None
    return max(0.0, min(1.0, (float(value) - low) / max(1e-12, high - low)))


def score_region(measure: Mapping[str, Any]) -> Dict[str, Any]:
    """0..100 score from one region's measurements (missing terms are skipped)."""
    terms = {
        "shape": None if measure.get("normalized_mean_error") is None else
        max(0.0, 1.0 - measure["normalized_mean_error"] / THRESHOLDS["error_zero_score"]),
        "shape_p95": None if measure.get("normalized_p95_error") is None else
        max(0.0, 1.0 - measure["normalized_p95_error"] / THRESHOLDS["p95_zero_score"]),
        "thickness": _ramp(measure.get("thickness_retention"), 0.5, 0.95),
        "silhouette": _ramp(measure.get("silhouette_iou"), 0.5, 0.95),
        "coverage": _ramp(measure.get("coverage"), 0.5, 0.95),
    }
    used = {k: v for k, v in terms.items() if v is not None}
    total = sum(WEIGHTS[k] for k in used)
    score = 100.0 * sum(WEIGHTS[k] * v for k, v in used.items()) / total if total else None
    reasons = []
    if measure.get("candidate_triangles") == 0:
        reasons.append("LODに対応する三角形が0")
    if measure.get("coverage") is not None and measure["coverage"] < THRESHOLDS["lost_coverage"]:
        reasons.append("元形状の%.0f%%しか近傍に残っていない" % (100 * measure["coverage"]))
    if measure.get("thickness_retention") is not None and measure["thickness_retention"] < THRESHOLDS["lost_thickness"]:
        reasons.append("断面の厚みが%.0f%%まで潰れた" % (100 * measure["thickness_retention"]))
    if measure.get("silhouette_iou") is not None and measure["silhouette_iou"] < THRESHOLDS["lost_silhouette_iou"]:
        reasons.append("シルエット一致率%.0f%%" % (100 * measure["silhouette_iou"]))
    lost = bool(reasons)
    return {"score": 0.0 if lost else (round(score, 2) if score is not None else None),
            "terms": {k: (round(v, 4) if v is not None else None) for k, v in terms.items()},
            "lost": lost, "lost_reasons": reasons}


def region_weight(region: Mapping[str, Any]) -> float:
    semantic = region.get("semantic") or {}
    importance = semantic.get("importance") or {}
    peak = max([float(importance.get(c, 0.5)) for c in contract.CHANNELS] or [0.5])
    return 0.5 + 0.5 * peak


def aggregate(regions: Sequence[Mapping[str, Any]], results: Mapping[str, Mapping[str, Any]],
              power: float = -4.0) -> Dict[str, Any]:
    """Worst-dominated overall score: weighted power mean (p<0) + cap on lost parts."""
    scored = [(r, results[r["region_id"]]) for r in regions
              if r["region_id"] in results and results[r["region_id"]].get("score") is not None]
    if not scored:
        return {"overall_score": None, "worst_region_score": None, "worst_region_id": None,
                "mean_region_score": None, "lost_region_ids": [], "lost_region_count": 0}
    total_w = sum(region_weight(r) for r, _ in scored)
    eps = 1.0
    mean_p = sum(region_weight(r) * (max(eps, res["score"]) ** power) for r, res in scored) / total_w
    overall = mean_p ** (1.0 / power)
    worst_region, worst = min(scored, key=lambda item: item[1]["score"])
    lost = [r["region_id"] for r, res in scored if res.get("lost")]
    important_lost = [r["region_id"] for r, res in scored
                      if res.get("lost") and region_weight(r) >= 0.5 + 0.5 * THRESHOLDS["important"]]
    if important_lost:
        overall = min(overall, THRESHOLDS["lost_cap"])
    mean = sum(region_weight(r) * res["score"] for r, res in scored) / total_w
    return {
        "overall_score": round(overall, 2),
        "worst_region_score": round(worst["score"], 2),
        "worst_region_id": worst_region["region_id"],
        "mean_region_score": round(mean, 2),
        "lost_region_ids": lost,
        "lost_region_count": len(lost),
        "important_lost_region_ids": important_lost,
        "method": "weighted power mean p=%g over region scores; important lost region caps at %g"
                  % (power, THRESHOLDS["lost_cap"]),
    }


def warnings_for(evaluation: Mapping[str, Any], regions: Sequence[Mapping[str, Any]]) -> List[str]:
    lookup = {r["region_id"]: r for r in regions}
    output = []
    for region_id, result in (evaluation.get("regions") or {}).items():
        region = lookup.get(region_id, {})
        name = (region.get("semantic") or {}).get("label") or region_id
        if result.get("lost"):
            output.append("部位消失の疑い: %s (%s) - %s" % (region_id, name, " / ".join(result.get("lost_reasons", []))))
        elif result.get("score") is not None and result["score"] < THRESHOLDS["warn_region_score"]:
            output.append("部位品質低下: %s (%s) score %.0f" % (region_id, name, result["score"]))
        if result.get("floor_violation"):
            output.append("最低保証未達: %s 三角形 %d < %d" % (region_id, result.get("candidate_triangles", 0),
                                                       result.get("floor_triangles", 0)))
    return output


# ---------------------------------------------------------------- Maya part
def _fn_mesh(node: str):
    import maya.api.OpenMaya as om
    selection = om.MSelectionList()
    selection.add(node)
    path = selection.getDagPath(0)
    if path.apiType() == om.MFn.kTransform:
        path.extendToShape()
    return om.MFnMesh(path)


def _thickness(mesh, accel, point, normal, limit: float) -> Optional[float]:
    import maya.api.OpenMaya as om
    direction = om.MFloatVector(-normal.x, -normal.y, -normal.z)
    origin = om.MFloatPoint(point.x + direction.x * limit * 1e-3, point.y + direction.y * limit * 1e-3,
                            point.z + direction.z * limit * 1e-3)
    try:
        hit = mesh.closestIntersection(origin, direction, om.MSpace.kWorld, limit, False, accelParams=accel)
    except RuntimeError:
        return None
    if hit is None or hit[2] < 0:
        return None
    return float(hit[1])


def _mesh_arrays(mesh):
    import maya.api.OpenMaya as om
    points = mesh.getPoints(om.MSpace.kWorld)
    counts, ids = mesh.getVertices()
    polygons, cursor = [], 0
    for count in counts:
        polygons.append([int(i) for i in ids[cursor:cursor + count]])
        cursor += count
    return [(p.x, p.y, p.z) for p in points], polygons


def evaluate(source: str, candidate: str, document: Mapping[str, Any], samples_per_region: int = 64,
             render_size: int = 128, source_cache: Optional[Dict[str, Any]] = None, cancel=None) -> Dict[str, Any]:
    """Measure every partition region of ``document`` on ``candidate``."""
    import maya.api.OpenMaya as om
    regions = contract.partition_regions(document)
    face_region = document.get("face_region") or []
    src, cand = _fn_mesh(source), _fn_mesh(candidate)
    if src.numPolygons != len(face_region):
        return {"status": "failed", "reason": "region contract is stale (face count changed)"}
    cache = source_cache if source_cache is not None else {}
    accel_src = cache.get("accel") or src.autoUniformGridParams()
    cache["accel"] = accel_src
    accel_cand = cand.autoUniformGridParams()
    src_points = src.getPoints(om.MSpace.kWorld)
    index_of = {r["region_id"]: i for i, r in enumerate(regions)}
    diagonal = float(document.get("source", {}).get("diagonal") or 0.0)
    if not diagonal:
        box = [(min(p[i] for p in src_points), max(p[i] for p in src_points)) for i in range(3)]
        diagonal = math.sqrt(sum((b - a) ** 2 for a, b in box)) or 1.0

    # LOD faces -> source region (nearest source surface)
    cand_vertices, cand_polygons = _mesh_arrays(cand)
    cand_region = []
    cand_tris: Dict[str, int] = {r["region_id"]: 0 for r in regions}
    for polygon in cand_polygons:
        if cancel and len(cand_region) % 256 == 0 and cancel():
            raise RuntimeError("Region evaluation cancelled")
        n = float(len(polygon))
        c = om.MPoint(sum(cand_vertices[v][0] for v in polygon) / n, sum(cand_vertices[v][1] for v in polygon) / n,
                      sum(cand_vertices[v][2] for v in polygon) / n)
        _, face = src.getClosestPoint(c, om.MSpace.kWorld)
        region_id = face_region[face] if 0 <= face < len(face_region) else None
        cand_region.append(index_of.get(region_id, -1))
        if region_id in cand_tris:
            cand_tris[region_id] += max(1, len(polygon) - 2)

    # Silhouettes in the source PCA frame (same as the preview).
    frame = (document.get("segmentation") or {}).get("pca_frame")
    silhouettes: Dict[str, Optional[float]] = {}
    global_iou = None
    if frame:
        if "renders" not in cache:
            src_vertices, src_polygons = _mesh_arrays(src)
            cache["renders"] = part_render.render_views(src_vertices, src_polygons, frame, size=render_size,
                                                        cancel=cancel)
            cache["src_label"] = [index_of.get(r, -1) for r in face_region]
        renders = cache["renders"]
        span = renders[0]["span"]
        cand_renders = part_render.render_views(cand_vertices, cand_polygons, frame, size=render_size, span=span,
                                                cancel=cancel)
        inter = [0] * len(regions)
        union = [0] * len(regions)
        fg_inter = fg_union = 0
        for a, b in zip(renders, cand_renders):
            for fa, fb in zip(a["face_ids"], b["face_ids"]):
                ra = cache["src_label"][fa] if fa >= 0 else -2
                rb = cand_region[fb] if fb >= 0 else -2
                if fa >= 0 or fb >= 0:
                    fg_union += 1
                    if fa >= 0 and fb >= 0:
                        fg_inter += 1
                if ra >= 0:
                    union[ra] += 1
                    if ra == rb:
                        inter[ra] += 1
                if rb >= 0 and rb != ra:
                    union[rb] += 1
        global_iou = fg_inter / float(fg_union) if fg_union else None
        for i, r in enumerate(regions):
            silhouettes[r["region_id"]] = (inter[i] / float(union[i])) if union[i] >= 8 else None

    results: Dict[str, Dict[str, Any]] = {}
    for region in regions:
        region_id = region["region_id"]
        faces = region.get("face_indices") or []
        scale = float((region.get("descriptors") or {}).get("diameter_median") or 0.0)
        if scale <= 0.0:
            scale = math.sqrt(max(1e-12, float(region.get("area", 0.0))))
        step = max(1, int(math.ceil(len(faces) / float(samples_per_region))))
        errors, ratios, covered = [], [], 0
        for face in faces[::step]:
            ids = src.getPolygonVertices(face)
            p = om.MPoint(sum(src_points[v].x for v in ids) / len(ids), sum(src_points[v].y for v in ids) / len(ids),
                          sum(src_points[v].z for v in ids) / len(ids))
            q, cand_face = cand.getClosestPoint(p, om.MSpace.kWorld)
            error = (p - q).length()
            errors.append(error)
            if error <= 0.1 * scale:
                covered += 1
            n_src = src.getPolygonNormal(face, om.MSpace.kWorld)
            t_src = _thickness(src, accel_src, p, n_src, 2.0 * diagonal)
            if t_src and t_src > 1e-9:
                n_cand = cand.getPolygonNormal(cand_face, om.MSpace.kWorld)
                t_cand = _thickness(cand, accel_cand, q, n_cand, 2.0 * diagonal)
                if t_cand is not None:
                    ratios.append(t_cand / t_src)
        errors.sort()
        measure = {
            "sample_count": len(errors),
            "local_scale": scale,
            "normalized_mean_error": (sum(errors) / len(errors) / scale) if errors else None,
            "normalized_p95_error": (errors[min(len(errors) - 1, int(0.95 * len(errors)))] / scale) if errors else None,
            "coverage": covered / float(len(errors)) if errors else None,
            "thickness_retention": (sorted(min(r, 1.0) for r in ratios)[len(ratios) // 2]) if ratios else None,
            "thickness_ratio_median": (sorted(ratios)[len(ratios) // 2]) if ratios else None,
            "silhouette_iou": silhouettes.get(region_id),
            "source_triangles": int(region.get("triangle_count", 0)),
            "candidate_triangles": cand_tris.get(region_id, 0),
        }
        measure["triangle_retention"] = (measure["candidate_triangles"] / float(measure["source_triangles"])
                                         if measure["source_triangles"] else None)
        floor = contract.policy_floor(region)
        measure["floor_triangles"] = floor
        measure["floor_violation"] = bool(floor and measure["candidate_triangles"] < floor)
        measure.update(score_region(measure))
        results[region_id] = {k: (round(v, 5) if isinstance(v, float) else v) for k, v in measure.items()}
    evaluation = {"status": "measured", "regions": results, "global_silhouette_iou":
                  round(global_iou, 5) if global_iou is not None else None,
                  "conditions": {"samples_per_region": samples_per_region, "render_size": render_size,
                                 "views": list(part_render.VIEW_NAMES), "scale": "region median diameter",
                                 "skin_deformation": "not measured"}}
    evaluation.update(aggregate(regions, results))
    return evaluation
