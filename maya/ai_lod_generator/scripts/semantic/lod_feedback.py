# -*- coding: utf-8 -*-
"""Measure how far a generated LOD drifted from its source, per face and per label.

Pure Python (stdlib only).  Maya is only touched inside ``evaluate_maya``.
Error = distance from a source face sample to the nearest LOD triangle,
normalised by the source bounding-box diagonal.  A uniform grid keeps ~20k
source faces vs ~5k LOD faces in a few seconds.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import landmarks, part_render


def _triangulate(vertices, polygons):
    tris = []
    for poly in polygons:
        for k in range(1, len(poly) - 1):
            tris.append((poly[0], poly[k], poly[k + 1]))
    return tris


def _bbox(vertices):
    if not vertices:
        return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
    xs = [float(v[0]) for v in vertices]
    ys = [float(v[1]) for v in vertices]
    zs = [float(v[2]) for v in vertices]
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


def _diagonal(vertices) -> float:
    lo, hi = _bbox(vertices)
    return math.sqrt(sum((hi[i] - lo[i]) ** 2 for i in range(3))) or 1.0


def _tri_dist_sq(px, py, pz, t) -> float:
    """Squared distance from point to triangle (Ericson, Real-Time Collision Detection)."""
    ax, ay, az, abx, aby, abz, acx, acy, acz = t
    apx, apy, apz = px - ax, py - ay, pz - az
    d1 = abx * apx + aby * apy + abz * apz
    d2 = acx * apx + acy * apy + acz * apz
    if d1 <= 0.0 and d2 <= 0.0:
        return apx * apx + apy * apy + apz * apz
    bpx, bpy, bpz = apx - abx, apy - aby, apz - abz
    d3 = abx * bpx + aby * bpy + abz * bpz
    d4 = acx * bpx + acy * bpy + acz * bpz
    if d3 >= 0.0 and d4 <= d3:
        return bpx * bpx + bpy * bpy + bpz * bpz
    vc = d1 * d4 - d3 * d2
    if vc <= 0.0 and d1 >= 0.0 and d3 <= 0.0:
        v = d1 / (d1 - d3) if d1 != d3 else 0.0
        dx, dy, dz = apx - v * abx, apy - v * aby, apz - v * abz
        return dx * dx + dy * dy + dz * dz
    cpx, cpy, cpz = apx - acx, apy - acy, apz - acz
    d5 = abx * cpx + aby * cpy + abz * cpz
    d6 = acx * cpx + acy * cpy + acz * cpz
    if d6 >= 0.0 and d5 <= d6:
        return cpx * cpx + cpy * cpy + cpz * cpz
    vb = d5 * d2 - d1 * d6
    if vb <= 0.0 and d2 >= 0.0 and d6 <= 0.0:
        w = d2 / (d2 - d6) if d2 != d6 else 0.0
        dx, dy, dz = apx - w * acx, apy - w * acy, apz - w * acz
        return dx * dx + dy * dy + dz * dz
    va = d3 * d6 - d5 * d4
    if va <= 0.0 and (d4 - d3) >= 0.0 and (d5 - d6) >= 0.0:
        den = (d4 - d3) + (d5 - d6)
        w = (d4 - d3) / den if den != 0.0 else 0.0
        dx = apx - abx - w * (acx - abx)
        dy = apy - aby - w * (acy - aby)
        dz = apz - abz - w * (acz - abz)
        return dx * dx + dy * dy + dz * dz
    den = va + vb + vc
    if den == 0.0:
        return apx * apx + apy * apy + apz * apz
    v = vb / den
    w = vc / den
    dx = apx - v * abx - w * acx
    dy = apy - v * aby - w * acy
    dz = apz - v * abz - w * acz
    return dx * dx + dy * dy + dz * dz


class _TriGrid(object):
    def __init__(self, vertices, tris):
        self.tris = []
        lo, hi = _bbox(vertices)
        diag = math.sqrt(sum((hi[i] - lo[i]) ** 2 for i in range(3))) or 1.0
        n = max(1, len(tris))
        self.cell = max(diag / max(4.0, math.sqrt(n) * 1.2), diag * 1.0e-6)
        self.origin = lo
        inv = 1.0 / self.cell
        self.inv = inv
        cells: Dict[Tuple[int, int, int], List[int]] = {}
        ox, oy, oz = lo
        for a, b, c in tris:
            pa, pb, pc = vertices[a], vertices[b], vertices[c]
            ax, ay, az = float(pa[0]), float(pa[1]), float(pa[2])
            bx, by, bz = float(pb[0]), float(pb[1]), float(pb[2])
            cx, cy, cz = float(pc[0]), float(pc[1]), float(pc[2])
            idx = len(self.tris)
            self.tris.append((ax, ay, az, bx - ax, by - ay, bz - az, cx - ax, cy - ay, cz - az))
            x0 = int((min(ax, bx, cx) - ox) * inv)
            x1 = int((max(ax, bx, cx) - ox) * inv)
            y0 = int((min(ay, by, cy) - oy) * inv)
            y1 = int((max(ay, by, cy) - oy) * inv)
            z0 = int((min(az, bz, cz) - oz) * inv)
            z1 = int((max(az, bz, cz) - oz) * inv)
            for ix in range(x0, x1 + 1):
                for iy in range(y0, y1 + 1):
                    for iz in range(z0, z1 + 1):
                        cells.setdefault((ix, iy, iz), []).append(idx)
        self.cells = cells
        self.dims = (int((hi[0] - ox) * inv) + 1, int((hi[1] - oy) * inv) + 1, int((hi[2] - oz) * inv) + 1)

    def nearest_dist_sq(self, px, py, pz) -> float:
        cells = self.cells
        tris = self.tris
        inv = self.inv
        ox, oy, oz = self.origin
        cx = int(math.floor((px - ox) * inv))
        cy = int(math.floor((py - oy) * inv))
        cz = int(math.floor((pz - oz) * inv))
        # how many rings until the whole grid has certainly been covered
        max_r = max(
            max(abs(cx), abs(cx - self.dims[0])), max(abs(cy), abs(cy - self.dims[1])),
            max(abs(cz), abs(cz - self.dims[2])),
        ) + 1
        best = math.inf
        cell = self.cell
        r = 0
        while r <= max_r:
            if r == 0:
                ring = [(cx, cy, cz)]
            else:
                ring = _shell(cx, cy, cz, r)
            for key in ring:
                bucket = cells.get(key)
                if bucket:
                    for ti in bucket:
                        d = _tri_dist_sq(px, py, pz, tris[ti])
                        if d < best:
                            best = d
            if best < math.inf:
                reach = r * cell
                if best <= reach * reach:
                    break
            r += 1
        return best


def _shell(cx, cy, cz, r):
    out = []
    rng = range(-r, r + 1)
    for dx in rng:
        edge_x = dx == -r or dx == r
        for dy in rng:
            edge_xy = edge_x or dy == -r or dy == r
            if edge_xy:
                for dz in rng:
                    out.append((cx + dx, cy + dy, cz + dz))
            else:
                out.append((cx + dx, cy + dy, cz - r))
                out.append((cx + dx, cy + dy, cz + r))
    return out


def _samples(vertices, poly, samples_per_face):
    n = len(poly)
    cx = sum(float(vertices[i][0]) for i in poly) / n
    cy = sum(float(vertices[i][1]) for i in poly) / n
    cz = sum(float(vertices[i][2]) for i in poly) / n
    pts = [(cx, cy, cz)]
    for k in range(min(max(0, int(samples_per_face) - 1), n)):
        v = vertices[poly[k]]
        pts.append((0.5 * (cx + float(v[0])), 0.5 * (cy + float(v[1])), 0.5 * (cz + float(v[2]))))
    return pts


def per_face_error(
    src_vertices: Sequence[Sequence[float]],
    src_polygons: Sequence[Sequence[int]],
    lod_vertices: Sequence[Sequence[float]],
    lod_polygons: Sequence[Sequence[int]],
    samples_per_face: int = 1,
) -> List[float]:
    """Mean distance of each source face's sample(s) to the LOD surface / source bbox diagonal."""
    diag = _diagonal(src_vertices)
    tris = _triangulate(lod_vertices, lod_polygons)
    if not tris:
        return [1.0] * len(src_polygons)
    grid = _TriGrid(lod_vertices, tris)
    errors = []
    for poly in src_polygons:
        if len(poly) < 3:
            errors.append(0.0)
            continue
        pts = _samples(src_vertices, poly, samples_per_face)
        total = 0.0
        for px, py, pz in pts:
            total += math.sqrt(grid.nearest_dist_sq(px, py, pz))
        errors.append(total / len(pts) / diag)
    return errors


def _p95(values: List[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = int(math.ceil(0.95 * len(ordered))) - 1
    return ordered[max(0, min(len(ordered) - 1, rank))]


def label_stats(
    errors: Sequence[float],
    face_labels: Sequence[str],
    face_categories: Optional[Sequence[str]] = None,
    face_sides: Optional[Sequence[str]] = None,
) -> List[Dict[str, Any]]:
    """Aggregate errors by label: ``[{label, category, side, mean, p95, max, faces}]``, worst mean first."""
    groups: Dict[str, Dict[str, Any]] = {}
    for i, err in enumerate(errors):
        label = face_labels[i] if i < len(face_labels) else ""
        g = groups.get(label)
        if g is None:
            g = {
                "label": label,
                "category": (face_categories[i] if face_categories and i < len(face_categories) else ""),
                "side": (face_sides[i] if face_sides and i < len(face_sides) else "center"),
                "values": [],
            }
            groups[label] = g
        g["values"].append(float(err))
    rows = []
    for g in groups.values():
        vals = g.pop("values")
        g.update({"mean": sum(vals) / len(vals), "p95": _p95(vals), "max": max(vals), "faces": len(vals)})
        rows.append(g)
    rows.sort(key=lambda r: (-r["mean"], r["label"]))
    return rows


def _heat_scale(errors: Sequence[float]) -> List[float]:
    if not errors:
        return []
    top = max(_p95(list(errors)), max(errors) * 0.5, 1.0e-12)
    return [max(0.0, min(1.0, e / top)) for e in errors]


def error_images(
    src_vertices,
    src_polygons,
    errors: Sequence[float],
    up_axis: Optional[Sequence[float]] = None,
    size: int = 256,
) -> bytes:
    """PNG: three-view heatmap of per-face error on the source (blue = none, red = worst)."""
    up = tuple(up_axis) if up_axis else (0.0, 1.0, 0.0)
    frame = part_render.world_frame(src_vertices, up)
    buffers = part_render.render_views(src_vertices, src_polygons, frame, part_render.THREE_VIEW_NAMES, size)
    values = _heat_scale(errors)
    images = [landmarks.colourise_heatmap(buf, values) for buf in buffers]
    width, height, canvas = part_render.grid(images, size, columns=len(images))
    return part_render.encode_png(width, height, canvas)


def _shaded(buffer) -> List[List[int]]:
    size = int(buffer["size"])
    rgb = [[32, 35, 40] for _ in range(size * size)]
    for slot, face in enumerate(buffer["face_ids"]):
        if face >= 0:
            s = int(40 + 200 * float(buffer["shade"][slot]))
            rgb[slot] = [s, s, s]
    return rgb


def comparison_sheet(
    src_vertices,
    src_polygons,
    lod_vertices,
    lod_polygons,
    up_axis: Optional[Sequence[float]] = None,
    size: int = 256,
) -> bytes:
    """PNG: top row source, bottom row LOD, three views, identical camera/scale."""
    up = tuple(up_axis) if up_axis else (0.0, 1.0, 0.0)
    frame = part_render.world_frame(src_vertices, up)
    views = part_render.THREE_VIEW_NAMES
    span = None
    src_buffers = part_render.render_views(src_vertices, src_polygons, frame, views, size)
    if src_buffers:
        span = src_buffers[0]["span"]
    lod_buffers = part_render.render_views(lod_vertices, lod_polygons, frame, views, size, span=span)
    images = [_shaded(b) for b in src_buffers] + [_shaded(b) for b in lod_buffers]
    width, height, canvas = part_render.grid(images, size, columns=len(views))
    return part_render.encode_png(width, height, canvas)


def evaluate(
    src_data: Mapping[str, Any],
    lod_data: Mapping[str, Any],
    layers: Optional[Mapping[str, Any]] = None,
    up_axis: Optional[Sequence[float]] = None,
    with_images: bool = False,
    samples_per_face: int = 1,
) -> Dict[str, Any]:
    """Evaluate a LOD against its source.

    ``src_data`` / ``lod_data``: ``{"vertices", "polygons"}`` (e.g. ``part_workflow.mesh_data``).
    ``layers``: importance layer doc (supplies face_labels/categories/sides) or None.
    Returns ``{"errors", "stats", "summary"}`` and, with ``with_images``, ``"images"``
    ``{"error_png", "comparison_png"}`` (bytes).
    """
    sv, sp = src_data["vertices"], src_data["polygons"]
    lv, lp = lod_data["vertices"], lod_data["polygons"]
    errors = per_face_error(sv, sp, lv, lp, samples_per_face)
    layers = layers or {}
    labels = list(layers.get("face_labels") or [])
    if len(labels) != len(errors):
        labels = ["all"] * len(errors)
        cats = sides = None
    else:
        cats = layers.get("face_categories")
        sides = layers.get("face_sides")
    stats = label_stats(errors, labels, cats, sides)
    summary = {
        "source_faces": len(sp),
        "lod_faces": len(lp),
        "mean_error": sum(errors) / len(errors) if errors else 0.0,
        "p95_error": _p95(list(errors)),
        "max_error": max(errors) if errors else 0.0,
        "worst_labels": [row["label"] for row in stats[:5]],
    }
    result: Dict[str, Any] = {"errors": errors, "stats": stats, "summary": summary}
    if with_images:
        result["images"] = {
            "error_png": error_images(sv, sp, errors, up_axis),
            "comparison_png": comparison_sheet(sv, sp, lv, lp, up_axis),
        }
    return result


def evaluate_maya(
    source_node: str,
    lod_node: str,
    layers: Optional[Mapping[str, Any]] = None,
    up_axis: Optional[Sequence[float]] = None,
    with_images: bool = False,
) -> Dict[str, Any]:
    """Maya adapter: read both meshes (world space) via ``part_workflow.mesh_data`` and evaluate."""
    from . import part_workflow  # lazy: needs maya.api.OpenMaya at call time

    if up_axis is None:
        up_axis = part_workflow.scene_up_axis()
    return evaluate(
        part_workflow.mesh_data(source_node), part_workflow.mesh_data(lod_node), layers, up_axis, with_images
    )
