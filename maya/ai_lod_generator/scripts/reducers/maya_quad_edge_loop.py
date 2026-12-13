# -*- coding: utf-8 -*-
"""Maya 2026 adapter for Semantic Edge-Loop + Quad hybrid reduction with region budget control.

Author: Sona

Stage 1 removes full topology-safe quad edge loops (`cmds.polyDelEdge(cleanVertices=True)`)
guided by Semantic Phase 1 weights, local-scale curvature error, tubular cross-section guards,
and per-region triangle budgets.
Stage 2 (invoked when loop removal alone cannot reach deep target ratios such as LOD2/3)
carries surviving region metadata and remaining budgets into `maya_poly_reduce`
(`keepQuadsWeight=1.0` + adaptive budget-guided vertex weights), with automatic retry and
per-region partial-face fallback if any region disappears or violates its minimum floor.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from . import maya_poly_reduce, quad_edge_loop_core, semantic_vertex_weights

Edge = Tuple[int, int]


def _maya():
    try:
        import maya.cmds as cmds
        import maya.api.OpenMaya as om
    except ImportError as exc:
        raise RuntimeError("maya_quad_edge_loop must run inside Maya 2026.") from exc
    return cmds, om


def _dag_path(node: str):
    _cmds, om = _maya()
    selection = om.MSelectionList()
    selection.add(node)
    path = selection.getDagPath(0)
    if path.apiType() == om.MFn.kTransform:
        path.extendToShape()
    return path


def _edge_key(a: int, b: int) -> Edge:
    return (a, b) if a < b else (b, a)


def _uv_seam_edges(path: Any, fn_mesh: Any) -> List[Edge]:
    _cmds, om = _maya()
    try:
        uv_set = fn_mesh.currentUVSetName()
    except RuntimeError:
        return []
    edge_it = om.MItMeshEdge(path)
    poly_it = om.MItMeshPolygon(path)
    seams: List[Edge] = []
    while not edge_it.isDone():
        connected = list(edge_it.getConnectedFaces())
        if len(connected) == 2:
            u = int(edge_it.vertexId(0))
            v = int(edge_it.vertexId(1))
            pair = _edge_key(u, v)
            uv_pairs = []
            for face_id in connected:
                poly_it.setIndex(int(face_id))
                verts = [int(item) for item in poly_it.getVertices()]
                try:
                    local_u = verts.index(pair[0])
                    local_v = verts.index(pair[1])
                    uv_u = int(poly_it.getUVIndex(local_u, uv_set))
                    uv_v = int(poly_it.getUVIndex(local_v, uv_set))
                    uv_pairs.append((uv_u, uv_v))
                except (RuntimeError, ValueError):
                    uv_pairs = []
                    break
            if len(uv_pairs) == 2 and uv_pairs[0] != uv_pairs[1]:
                seams.append(pair)
        edge_it.next()
    return seams


def _material_boundary_edges(path: Any, fn_mesh: Any) -> List[Edge]:
    _cmds, om = _maya()
    try:
        _shaders, face_shader_indices = fn_mesh.getConnectedShaders(0)
        indices = [int(item) for item in face_shader_indices]
    except RuntimeError:
        return []
    if not indices:
        return []
    edge_it = om.MItMeshEdge(path)
    borders: List[Edge] = []
    while not edge_it.isDone():
        connected = list(edge_it.getConnectedFaces())
        if len(connected) == 2:
            f0, f1 = int(connected[0]), int(connected[1])
            if f0 < len(indices) and f1 < len(indices) and indices[f0] != indices[f1]:
                borders.append(_edge_key(int(edge_it.vertexId(0)), int(edge_it.vertexId(1))))
        edge_it.next()
    return borders


def _hard_and_crease_edges(path: Any, fn_mesh: Any) -> Tuple[List[Edge], List[Edge]]:
    _cmds, om = _maya()
    crease_ids = set()
    try:
        edge_ids, crease_values = fn_mesh.getCreaseEdges()
        crease_ids = {
            int(edge_id)
            for edge_id, value in zip(edge_ids, crease_values)
            if float(value) > 1.0e-5
        }
    except RuntimeError:
        crease_ids = set()

    hard_edges: List[Edge] = []
    crease_edges: List[Edge] = []
    edge_it = om.MItMeshEdge(path)
    while not edge_it.isDone():
        pair = _edge_key(int(edge_it.vertexId(0)), int(edge_it.vertexId(1)))
        if not edge_it.isSmooth and not edge_it.onBoundary():
            hard_edges.append(pair)
        if int(edge_it.index()) in crease_ids:
            crease_edges.append(pair)
        edge_it.next()
    return hard_edges, crease_edges


def extract_polygon_mesh(transform: str, preserve: Mapping[str, Any]) -> Dict[str, Any]:
    """Extract raw n-gon/quad/triangle faces, world vertices, edge ID map, and protected edges.

    Args:
        transform: Maya mesh transform path.
        preserve: Attribute preservation flags.

    Returns:
        Dictionary with ``vertices``, ``faces``, ``edge_index_map``, and ``protected_edges``.
    """
    _cmds, om = _maya()
    path = _dag_path(transform)
    fn_mesh = om.MFnMesh(path)

    points = [
        (float(pt.x), float(pt.y), float(pt.z))
        for pt in fn_mesh.getPoints(om.MSpace.kWorld)
    ]

    faces: List[Tuple[int, ...]] = []
    poly_it = om.MItMeshPolygon(path)
    while not poly_it.isDone():
        faces.append(tuple(int(v) for v in poly_it.getVertices()))
        poly_it.next()

    edge_index_map: Dict[Edge, int] = {}
    edge_it = om.MItMeshEdge(path)
    while not edge_it.isDone():
        key = _edge_key(int(edge_it.vertexId(0)), int(edge_it.vertexId(1)))
        edge_index_map[key] = int(edge_it.index())
        edge_it.next()

    hard_edges, crease_edges = _hard_and_crease_edges(path, fn_mesh)
    protected: Dict[str, List[Edge]] = {
        "uv": _uv_seam_edges(path, fn_mesh) if preserve.get("uv_border", True) else [],
        "material": (
            _material_boundary_edges(path, fn_mesh)
            if preserve.get("material_border", True)
            else []
        ),
        "hard_edge": hard_edges if preserve.get("hard_edge", True) else [],
        "crease": crease_edges if preserve.get("crease_edge", True) else [],
    }

    return {
        "vertices": points,
        "faces": faces,
        "edge_index_map": edge_index_map,
        "protected_edges": protected,
    }


def map_weights_by_position(
    source_points: Sequence[Sequence[float]],
    source_weights: Sequence[float],
    current_points: Sequence[Sequence[float]],
) -> List[float]:
    """Transfer per-vertex weights onto surviving vertices after ``polyDelEdge``.

    ``polyDelEdge(cleanVertices=True)`` leaves surviving vertex positions untouched,
    so exact spatial lookup hits in O(V), with nearest-neighbor fallback for safety.

    Args:
        source_points: Original world-space vertex positions.
        source_weights: Original per-vertex protection weights in ``[0, 1]``.
        current_points: Current mesh world-space vertex positions.

    Returns:
        Per-vertex protection weights aligned to ``current_points``.
    """
    if not source_points or not source_weights or not current_points:
        return [0.0] * len(current_points)

    exact_lookup: Dict[Tuple[int, int, int], float] = {}
    for pt, weight in zip(source_points, source_weights):
        key = (
            int(round(float(pt[0]) * 100000.0)),
            int(round(float(pt[1]) * 100000.0)),
            int(round(float(pt[2]) * 100000.0)),
        )
        val = max(0.0, min(1.0, float(weight)))
        if val > exact_lookup.get(key, -1.0):
            exact_lookup[key] = val

    mapped: List[float] = []
    for pt in current_points:
        key = (
            int(round(float(pt[0]) * 100000.0)),
            int(round(float(pt[1]) * 100000.0)),
            int(round(float(pt[2]) * 100000.0)),
        )
        hit = exact_lookup.get(key)
        if hit is not None:
            mapped.append(hit)
            continue
        best_dist = float("inf")
        best_w = 0.0
        px, py, pz = float(pt[0]), float(pt[1]), float(pt[2])
        for s_pt, s_w in zip(source_points, source_weights):
            dx = px - float(s_pt[0])
            dy = py - float(s_pt[1])
            dz = pz - float(s_pt[2])
            d2 = dx * dx + dy * dy + dz * dz
            if d2 < best_dist:
                best_dist = d2
                best_w = max(0.0, min(1.0, float(s_w)))
        mapped.append(best_w)
    return mapped


def map_face_regions_via_source(
    source_fn_mesh: Any,
    source_face_region: Sequence[str],
    current_vertices: Sequence[Sequence[float]],
    current_faces: Sequence[Sequence[int]],
) -> List[str]:
    """Project source polygon region IDs onto current polygons via closest source surface.

    Args:
        source_fn_mesh: ``om.MFnMesh`` of the untouched source mesh.
        source_face_region: Region ID per source polygon.
        current_vertices: Current world-space vertex positions.
        current_faces: Current polygon vertex tuples.

    Returns:
        List of region IDs aligned with ``current_faces``.
    """
    if not source_face_region or not current_faces or source_fn_mesh is None:
        return []
    _cmds, om = _maya()
    total_src = len(source_face_region)
    mapped: List[str] = []
    for face in current_faces:
        if not face:
            mapped.append("")
            continue
        inv_n = 1.0 / float(len(face))
        cx = sum(current_vertices[v][0] for v in face) * inv_n
        cy = sum(current_vertices[v][1] for v in face) * inv_n
        cz = sum(current_vertices[v][2] for v in face) * inv_n
        _, src_face_id = source_fn_mesh.getClosestPoint(om.MPoint(cx, cy, cz), om.MSpace.kWorld)
        if 0 <= int(src_face_id) < total_src:
            mapped.append(str(source_face_region[int(src_face_id)]))
        else:
            mapped.append("")
    return mapped


def count_region_triangles(
    faces: Sequence[Sequence[int]],
    face_region: Sequence[str],
    known_regions: Optional[Sequence[str]] = None,
) -> Dict[str, int]:
    """Count triangles per region on the current mesh.

    Args:
        faces: Current polygon vertex tuples.
        face_region: Region ID per polygon.
        known_regions: Optional complete list of region IDs so zero-triangle regions
            remain explicitly visible.

    Returns:
        Dictionary mapping ``region_id`` to current triangle count.
    """
    counts: Dict[str, int] = {str(rid): 0 for rid in (known_regions or ())}
    limit = min(len(faces), len(face_region))
    for idx in range(limit):
        rid = str(face_region[idx])
        if not rid:
            continue
        counts[rid] = counts.get(rid, 0) + max(1, len(faces[idx]) - 2)
    return counts


def _assess_region_budget_compliance(
    actual_region_triangles: Mapping[str, int],
    budget_allocation: Optional[Mapping[str, Any]],
) -> Dict[str, Any]:
    """Check whether any region disappeared or severely violated its non-waived floor.

    Args:
        actual_region_triangles: Observed triangle count per region after reduction.
        budget_allocation: Per-LOD budget dictionary from ``region_budget.allocate_lod_budget``.

    Returns:
        Dictionary with ``disappeared_regions``, ``violated_regions``, ``total_deficit``,
        and ``surplus_regions``.
    """
    if not budget_allocation:
        return {
            "disappeared_regions": [],
            "violated_regions": [],
            "total_deficit": 0,
            "surplus_regions": [],
        }
    disappeared: List[str] = []
    violated: List[str] = []
    surplus: List[str] = []
    total_deficit = 0

    for rid, entry in (budget_allocation.get("regions") or {}).items():
        src_tri = int(entry.get("source_triangles", 0) or 0)
        if src_tri <= 0:
            continue
        actual = int(actual_region_triangles.get(rid, 0))
        floor_tri = int(entry.get("floor_triangles", 0) or 0)
        target_tri = int(entry.get("target_triangles", 0) or 0)
        waived = bool(entry.get("floor_waived_reason"))
        effective_min = target_tri if waived else floor_tri

        if actual <= 0:
            disappeared.append(rid)
            violated.append(rid)
            total_deficit += max(1, effective_min)
        elif effective_min > 0 and actual < int(math.floor(effective_min * 0.85)):
            violated.append(rid)
            total_deficit += effective_min - actual
        elif actual > int(math.ceil(max(target_tri, effective_min) * 1.15)):
            surplus.append(rid)

    return {
        "disappeared_regions": sorted(disappeared),
        "violated_regions": sorted(set(violated)),
        "total_deficit": total_deficit,
        "surplus_regions": sorted(surplus),
    }


def _copy_mesh_geometry(source_node: str, target_node: str) -> None:
    """Replace ``target_node``'s mesh shape contents by duplicating ``source_node`` cleanly."""
    cmds, _om = _maya()
    parent = (cmds.listRelatives(target_node, parent=True, fullPath=True) or [None])[0]
    short_name = target_node.rsplit("|", 1)[-1]
    temp = cmds.duplicate(
        source_node,
        returnRootsOnly=True,
        renameChildren=True,
        upstreamNodes=False,
    )[0]
    try:
        cmds.showHidden(temp)
    except RuntimeError:
        pass
    cmds.delete(target_node)
    temp_parent = (cmds.listRelatives(temp, parent=True, fullPath=True) or [None])[0]
    if parent and temp_parent != parent:
        parented = cmds.parent(temp, parent)
        if parented:
            temp = parented[0]
    cmds.rename(temp, short_name)


def reduce_mesh_hybrid(
    transform: str,
    remaining_ratio: float,
    preserve: Mapping[str, Any],
    source_vertex_weights: Optional[Sequence[float]] = None,
    *,
    max_loop_passes: int = 6,
    stage2_tolerance: float = 0.025,
    cancel: Optional[Callable[[], bool]] = None,
    source_transform: Optional[str] = None,
    region_contract: Optional[Mapping[str, Any]] = None,
    budget_allocation: Optional[Mapping[str, Any]] = None,
    policy: str = "balanced",
    adaptive_profile: Optional[Mapping[str, float]] = None,
    region_boosts: Optional[Mapping[str, float]] = None,
    semantic_report: Optional[Mapping[str, Any]] = None,
    ui_weights: Optional[Mapping[str, float]] = None,
) -> Dict[str, Any]:
    """Run Stage 1 Semantic Edge-Loop removal, then adaptive Stage 2 Quad polyReduce if needed.

    Maintains per-region metadata, local-scale curvature protection, tubular cross-section
    guards, and budget floors across both stages. When Stage 2 whole-mesh ``polyReduce``
    collapses or under-allocates protected regions, automatically retries with boosted
    vertex weights and falls back to targeted partial-face reduction on surplus regions.

    Args:
        transform: Duplicated Maya mesh transform to reduce in place.
        remaining_ratio: Requested global remaining ratio in ``(0.01, 0.99)``.
        preserve: Attribute preservation flag dictionary.
        source_vertex_weights: Optional initial per-vertex protection weights.
        max_loop_passes: Maximum independent edge-loop deletion passes in Stage 1.
        stage2_tolerance: Ratio overshoot margin below which Stage 2 is skipped.
        cancel: Optional cancellation callback.
        source_transform: Untouched source mesh node for exact region projection.
        region_contract: Optional ``ai_lod.region_contract`` v1 document.
        budget_allocation: Optional per-LOD budget from ``region_budget.allocate_lod_budget``.
        policy: Optimization policy (``"strict"``, ``"balanced"``, ``"quality_first"``).
        adaptive_profile: Optional adaptive weight profile dictionary.
        region_boosts: Optional per-region feedback boost values.
        semantic_report: Optional Phase 1 semantic report for Stage 2 weight recomputation.
        ui_weights: Optional UI channel weights.

    Returns:
        Detailed reducer result dictionary including ``reduction`` contract metadata.
    """
    cmds, om = _maya()
    requested_ratio = max(0.01, min(0.99, float(remaining_ratio)))
    effective_ratio = (
        max(0.01, min(0.99, float(budget_allocation["effective_remaining_ratio"])))
        if budget_allocation and budget_allocation.get("effective_remaining_ratio") is not None
        else requested_ratio
    )

    profile = dict(
        adaptive_profile
        or semantic_vertex_weights.compute_adaptive_weight_profile(
            effective_ratio, policy=policy
        )
    )
    loop_semantic_scale = float(profile.get("edge_loop_semantic_scale", 0.35))
    stage2_coeff = float(profile.get("vertex_weight_coefficient", 1.0))

    initial_extracted = extract_polygon_mesh(transform, preserve)
    source_points = initial_extracted["vertices"]
    initial_triangles = int(cmds.polyEvaluate(transform, triangle=True) or 0)
    target_triangles = (
        max(4, int(budget_allocation["effective_target_triangles"]))
        if budget_allocation and budget_allocation.get("effective_target_triangles") is not None
        else max(4, int(round(initial_triangles * effective_ratio)))
    )

    # Set up source region projection context (read-only on source_transform).
    source_face_region: List[str] = []
    source_fn_mesh = None
    region_meta_map: Dict[str, Dict[str, Any]] = {}
    known_region_ids: List[str] = []
    if region_contract:
        raw_fr = region_contract.get("face_region") or []
        if len(raw_fr) == len(initial_extracted["faces"]):
            source_face_region = [str(r) for r in raw_fr]
        region_meta_map = quad_edge_loop_core.extract_region_metadata_map(region_contract)
        known_region_ids = sorted(region_meta_map.keys())
        ref_node = source_transform if (source_transform and cmds.objExists(source_transform)) else None
        if ref_node is not None:
            source_fn_mesh = om.MFnMesh(_dag_path(ref_node))

    region_target_map: Dict[str, int] = {}
    region_floor_map: Dict[str, int] = {}
    if budget_allocation:
        for rid, entry in (budget_allocation.get("regions") or {}).items():
            region_target_map[str(rid)] = int(entry.get("target_triangles", 0) or 0)
            waived = bool(entry.get("floor_waived_reason"))
            region_floor_map[str(rid)] = (
                int(entry.get("target_triangles", 0) or 0)
                if waived
                else int(entry.get("floor_triangles", 0) or 0)
            )

    if source_vertex_weights is not None:
        initial_weights = [max(0.0, min(1.0, float(w))) for w in source_vertex_weights]
    elif budget_allocation and source_face_region:
        w_plan = semantic_vertex_weights.compute_budget_guided_vertex_weights(
            semantic_report,
            len(source_points),
            effective_ratio,
            ui_weights=ui_weights,
            policy=policy,
            budget_allocation=budget_allocation,
            faces=initial_extracted["faces"],
            face_region=source_face_region,
            region_boosts=region_boosts,
            adaptive_overrides=profile,
        )
        initial_weights = w_plan["vertex_weights"]
    else:
        initial_weights = [0.0] * len(source_points)

    pass_history: List[Dict[str, Any]] = []
    total_loops_removed = 0
    total_edges_removed = 0

    current_extracted = initial_extracted
    current_weights = list(initial_weights)
    current_face_region = list(source_face_region)
    current_region_triangles = (
        count_region_triangles(current_extracted["faces"], current_face_region, known_region_ids)
        if current_face_region
        else {}
    )
    current_triangles = initial_triangles
    user_paint = semantic_vertex_weights.project_user_paint(
        semantic_report, initial_extracted["faces"], len(source_points), ui_weights)
    user_coverage = [coverage for coverage, _ in user_paint]
    protected_paint = [coverage * max(0.0, 2.0 * value - 1.0) for coverage, value in user_paint]
    deferred_total = 0

    # ---------------- Stage 1: Budget-aware Semantic Edge-Loop removal ----------------
    for pass_index in range(1, max(1, int(max_loop_passes)) + 1):
        if cancel and cancel():
            break
        if current_triangles <= target_triangles:
            break

        candidates = quad_edge_loop_core.discover_removable_quad_loops(
            vertices=current_extracted["vertices"],
            faces=current_extracted["faces"],
            vertex_weights=current_weights,
            protected_edges=current_extracted["protected_edges"],
            semantic_scale=loop_semantic_scale,
            face_regions=current_face_region or None,
            region_metadata=region_meta_map or None,
        )
        eligible = candidates
        if protected_paint and loop_semantic_scale > 0.0:
            marks = map_weights_by_position(source_points, protected_paint, current_extracted["vertices"])
            # A whole-loop deletion cannot skip an authored vertex on the loop.
            # Defer these candidates to the vertex-weighted pass, which can.
            eligible = [loop for loop in candidates if not any(marks[v] > 0.0 for v in loop["vertices"])]
        deferred = len(candidates) - len(eligible)
        deferred_total += deferred
        batch = quad_edge_loop_core.select_independent_loop_batch(
            candidates=eligible,
            current_triangles=current_triangles,
            target_triangles=target_triangles,
            region_current_triangles=current_region_triangles or None,
            region_target_triangles=region_target_map or None,
            region_floor_triangles=region_floor_map or None,
        )
        if not batch:
            break

        edge_map = current_extracted["edge_index_map"]
        edge_components: List[str] = []
        for loop in batch:
            for e_key in loop["edges"]:
                edge_id = edge_map.get(tuple(e_key))
                if edge_id is not None:
                    edge_components.append("{0}.e[{1}]".format(transform, edge_id))

        if not edge_components:
            break

        cmds.polyDelEdge(
            edge_components,
            cleanVertices=True,
            constructionHistory=False,
        )
        try:
            cmds.delete(transform, constructionHistory=True)
        except RuntimeError:
            pass

        new_triangles = int(cmds.polyEvaluate(transform, triangle=True) or 0)
        loops_in_pass = len(batch)
        edges_in_pass = len(edge_components)
        total_loops_removed += loops_in_pass
        total_edges_removed += edges_in_pass
        pass_history.append(
            {
                "pass": pass_index,
                "candidate_loops_found": len(candidates),
                "loops_deferred_for_paint": deferred,
                "loops_removed": loops_in_pass,
                "edges_removed": edges_in_pass,
                "triangles_before": current_triangles,
                "triangles_after": new_triangles,
                "max_cost_in_batch": max(item["cost"] for item in batch),
            }
        )

        if new_triangles >= current_triangles:
            break
        current_triangles = new_triangles

        current_extracted = extract_polygon_mesh(transform, preserve)
        if source_face_region and source_fn_mesh is not None:
            current_face_region = map_face_regions_via_source(
                source_fn_mesh,
                source_face_region,
                current_extracted["vertices"],
                current_extracted["faces"],
            )
            current_region_triangles = count_region_triangles(
                current_extracted["faces"], current_face_region, known_region_ids
            )
        current_weights = map_weights_by_position(
            source_points, initial_weights, current_extracted["vertices"]
        )
        if current_triangles <= target_triangles:
            break

    region_triangles_after_stage1 = dict(current_region_triangles)
    actual_ratio_after_stage1 = (
        float(current_triangles) / float(initial_triangles)
        if initial_triangles > 0
        else 1.0
    )

    # ---------------- Stage 2: Budget-aware Quad polyReduce with retry & partial fallback ----------------
    stage2_result: Optional[Dict[str, Any]] = None
    stage2_retries = 0
    stage2_fallback_strategy = "none"
    need_stage2 = (
        current_triangles > target_triangles
        and (deferred_total > 0 or (actual_ratio_after_stage1 - effective_ratio) > float(stage2_tolerance))
    )

    if need_stage2:
        stage2_ratio = max(
            0.01, min(0.99, float(target_triangles) / float(max(1, current_triangles)))
        )
        input_geometry = {key: current_extracted[key] for key in ("vertices", "faces")}

        def _compute_stage2_weights(
            extracted: Mapping[str, Any],
            face_reg: Sequence[str],
            reg_tris: Mapping[str, int],
            extra_boosts: Optional[Mapping[str, float]] = None,
        ) -> Tuple[List[float], float]:
            merged_boosts = {str(k): float(v) for k, v in (region_boosts or {}).items()}
            for rid, val in (extra_boosts or {}).items():
                merged_boosts[str(rid)] = merged_boosts.get(str(rid), 0.0) + float(val)
            if budget_allocation and face_reg:
                plan = semantic_vertex_weights.compute_budget_guided_vertex_weights(
                    None,  # surviving mesh vertex count differs from source; use position-mapped semantic weights below
                    len(extracted["vertices"]),
                    effective_ratio,
                    ui_weights=ui_weights,
                    policy=policy,
                    budget_allocation=budget_allocation,
                    faces=extracted["faces"],
                    face_region=face_reg,
                    current_region_triangles=reg_tris,
                    region_boosts=merged_boosts,
                    adaptive_overrides=profile,
                )
                # Keep source intent through the second pass. Fully painted
                # vertices retain their authored values through live budget updates.
                surviving_sem = map_weights_by_position(
                    source_points, initial_weights, extracted["vertices"]
                )
                coverage = (map_weights_by_position(source_points, user_coverage, extracted["vertices"])
                            if user_coverage else [0.0] * len(surviving_sem))
                blended = [
                    round(bw + (sw - bw) * max(0.75, authored), 6)
                    for bw, sw, authored in zip(plan["vertex_weights"], surviving_sem, coverage)
                ]
                return blended, float(plan["adaptive_profile"]["vertex_weight_coefficient"])
            surviving = map_weights_by_position(
                source_points, initial_weights, extracted["vertices"]
            )
            return surviving, stage2_coeff

        snapshot_node: Optional[str] = None
        best_candidate_node: Optional[str] = None
        temp_nodes: List[str] = []

        try:
            # Keep Stage 1 result snapshot so we can safely retry or apply partial-face fallback
            # if whole-mesh polyReduce collapses thin regions.
            if budget_allocation and source_face_region and source_fn_mesh is not None:
                snapshot_node = cmds.duplicate(
                    transform,
                    returnRootsOnly=True,
                    renameChildren=True,
                    upstreamNodes=False,
                )[0]
                cmds.hide(snapshot_node)
                temp_nodes.append(snapshot_node)

            stage2_weights, eff_coeff = _compute_stage2_weights(
                current_extracted, current_face_region, current_region_triangles
            )
            stage2_result = maya_poly_reduce.reduce_mesh(
                transform,
                stage2_ratio,
                dict(preserve),
                keep_quads_weight=1.0,
                vertex_weights=stage2_weights,
                vertex_weight_coefficient=eff_coeff,
            )
            stage2_result["input_geometry"] = input_geometry

            if snapshot_node is not None:
                # Evaluate Stage 2 compliance against per-region floors
                post_extracted = extract_polygon_mesh(transform, preserve)
                post_face_region = map_face_regions_via_source(
                    source_fn_mesh,
                    source_face_region,
                    post_extracted["vertices"],
                    post_extracted["faces"],
                )
                post_reg_tris = count_region_triangles(
                    post_extracted["faces"], post_face_region, known_region_ids
                )
                compliance = _assess_region_budget_compliance(post_reg_tris, budget_allocation)
                post_total = int(cmds.polyEvaluate(transform, triangle=True) or 0)

                def _rank(comp: Mapping[str, Any], tri_count: int) -> Tuple[int, int, int]:
                    return (
                        len(comp["disappeared_regions"]),
                        int(comp["total_deficit"]),
                        abs(int(tri_count) - int(target_triangles)),
                    )

                best_rank = _rank(compliance, post_total)
                best_result = stage2_result

                # Retry A: Boost violated/disappeared regions strongly and re-run Stage 2 from snapshot
                if compliance["violated_regions"] or compliance["disappeared_regions"]:
                    stage2_retries += 1
                    retry_node = cmds.duplicate(
                        snapshot_node,
                        returnRootsOnly=True,
                        renameChildren=True,
                        upstreamNodes=False,
                    )[0]
                    cmds.hide(retry_node)
                    temp_nodes.append(retry_node)

                    extra_boosts = {
                        rid: (1.5 if rid in compliance["disappeared_regions"] else 0.9)
                        for rid in compliance["violated_regions"]
                    }
                    retry_weights, retry_coeff = _compute_stage2_weights(
                        current_extracted,
                        current_face_region,
                        current_region_triangles,
                        extra_boosts=extra_boosts,
                    )
                    retry_coeff *= 1.15
                    retry_res = maya_poly_reduce.reduce_mesh(
                        retry_node,
                        stage2_ratio,
                        dict(preserve),
                        keep_quads_weight=1.0,
                        vertex_weights=retry_weights,
                        vertex_weight_coefficient=retry_coeff,
                    )
                    retry_res["input_geometry"] = input_geometry
                    r_ext = extract_polygon_mesh(retry_node, preserve)
                    r_fr = map_face_regions_via_source(
                        source_fn_mesh, source_face_region, r_ext["vertices"], r_ext["faces"]
                    )
                    r_tris = count_region_triangles(r_ext["faces"], r_fr, known_region_ids)
                    r_comp = _assess_region_budget_compliance(r_tris, budget_allocation)
                    r_total = int(cmds.polyEvaluate(retry_node, triangle=True) or 0)
                    r_rank = _rank(r_comp, r_total)

                    if r_rank < best_rank:
                        best_rank = r_rank
                        best_candidate_node = retry_node
                        best_result = retry_res
                        compliance = r_comp
                        post_reg_tris = r_tris
                        stage2_fallback_strategy = "weight_boost_retry"

                # Fallback B: Targeted partial-face reduction on surplus regions ONLY when
                # severe collapse occurs (region disappeared or dropped below 55% of floor),
                # so minor count variance never over-reduces the core/torso silhouette.
                severe_regions = [
                    rid
                    for rid in compliance["violated_regions"]
                    if rid in compliance["disappeared_regions"]
                    or (
                        int(
                            (budget_allocation.get("regions") or {})
                            .get(rid, {})
                            .get("floor_triangles", 0)
                            or 0
                        )
                        > 0
                        and int(post_reg_tris.get(rid, 0))
                        < int(
                            math.floor(
                                int(
                                    (budget_allocation.get("regions") or {})
                                    .get(rid, {})
                                    .get("floor_triangles", 0)
                                    or 0
                                )
                                * 0.55
                            )
                        )
                    )
                ]
                if severe_regions:
                    protected_rids = set(severe_regions) | set(
                        compliance["disappeared_regions"]
                    )
                    eligible_faces = [
                        f_idx
                        for f_idx, rid in enumerate(current_face_region)
                        if rid not in protected_rids
                    ]
                    protected_tris = sum(
                        current_region_triangles.get(rid, 0) for rid in protected_rids
                    )
                    eligible_tris = max(0, current_triangles - protected_tris)
                    if eligible_faces and eligible_tris > 8:
                        stage2_retries += 1
                        partial_node = cmds.duplicate(
                            snapshot_node,
                            returnRootsOnly=True,
                            renameChildren=True,
                            upstreamNodes=False,
                        )[0]
                        cmds.hide(partial_node)
                        temp_nodes.append(partial_node)

                        # Floor partial_ratio at 0.25 so eligible core regions keep clean silhouette
                        desired_eligible_tris = max(
                            int(round(eligible_tris * 0.25)),
                            target_triangles - protected_tris,
                        )
                        partial_ratio = max(
                            0.25,
                            min(0.95, float(desired_eligible_tris) / float(eligible_tris)),
                        )
                        try:
                            partial_res = maya_poly_reduce.reduce_mesh_faces(
                                partial_node,
                                eligible_faces,
                                partial_ratio,
                                dict(preserve),
                                keep_quads_weight=1.0,
                                vertex_weights=stage2_weights,
                                vertex_weight_coefficient=eff_coeff,
                            )
                            partial_res["input_geometry"] = input_geometry
                            p_ext = extract_polygon_mesh(partial_node, preserve)
                            p_fr = map_face_regions_via_source(
                                source_fn_mesh,
                                source_face_region,
                                p_ext["vertices"],
                                p_ext["faces"],
                            )
                            p_tris = count_region_triangles(p_ext["faces"], p_fr, known_region_ids)
                            p_comp = _assess_region_budget_compliance(p_tris, budget_allocation)
                            p_total = int(cmds.polyEvaluate(partial_node, triangle=True) or 0)
                            p_rank = _rank(p_comp, p_total)
                            # Reject partial fallback if it introduces new violations on eligible regions
                            new_core_violations = set(p_comp["violated_regions"]) - protected_rids
                            if p_rank < best_rank and not new_core_violations:
                                best_rank = p_rank
                                best_candidate_node = partial_node
                                best_result = partial_res
                                stage2_fallback_strategy = "region_subset_poly_reduce"
                        except RuntimeError:
                            pass

                if best_candidate_node is not None:
                    _copy_mesh_geometry(best_candidate_node, transform)
                    stage2_result = best_result
        finally:
            for node in temp_nodes:
                if node and cmds.objExists(node):
                    try:
                        cmds.delete(node)
                    except RuntimeError:
                        pass

    final_triangles = int(cmds.polyEvaluate(transform, triangle=True) or 0)
    face_topology = maya_poly_reduce.measure_face_topology(transform)

    # Final per-face region mapping and per-region triangle counts for contract output
    lod_face_region: Optional[List[str]] = None
    region_triangles_final: Dict[str, int] = {}
    if source_face_region and source_fn_mesh is not None:
        final_ext = extract_polygon_mesh(transform, preserve)
        lod_face_region = map_face_regions_via_source(
            source_fn_mesh, source_face_region, final_ext["vertices"], final_ext["faces"]
        )
        region_triangles_final = count_region_triangles(
            final_ext["faces"], lod_face_region, known_region_ids
        )

    return {
        "algorithm": "semantic_edge_loop_quad_hybrid",
        "requested_remaining_ratio": requested_ratio,
        "effective_remaining_ratio": effective_ratio,
        "initial_triangles": initial_triangles,
        "target_triangles": target_triangles,
        "triangles_after_edge_loops": current_triangles,
        "final_triangles": final_triangles,
        "loops_removed": total_loops_removed,
        "loops_deferred_for_paint": deferred_total,
        "edges_removed": total_edges_removed,
        "loop_passes": pass_history,
        "stage2_applied": bool(stage2_result is not None),
        "stage2_reducer": stage2_result,
        "stage2_retries": stage2_retries,
        "stage2_fallback_strategy": stage2_fallback_strategy,
        "adaptive_profile": profile,
        "input_vertex_weights": initial_weights,
        "region_triangles_after_stage1": region_triangles_after_stage1,
        "region_triangles_final": region_triangles_final,
        "fallback_count": int((stage2_result or {}).get("fallback_count", 0)),
        "face_topology": face_topology,
        "reduction": {
            "method": "semantic_edge_loop_quad",
            "output_node": transform,
            "lod_face_region": lod_face_region,
            "region_triangles": region_triangles_final,
            "stage2_fallback_strategy": stage2_fallback_strategy,
        },
    }
