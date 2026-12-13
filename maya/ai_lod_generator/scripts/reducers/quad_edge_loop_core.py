# -*- coding: utf-8 -*-
"""Pure-Python topology-preserving Semantic Quad Edge-Loop (Polychord) simplifier.

Author: Sona

Detects closed quad strips whose central edge loop can be deleted
(`polyDelEdge(cleanVertices=True)`) while:
  1. Keeping 100% quad faces on affected strips without introducing new irregular poles,
  2. Never crossing or distorting UV seams, material boundaries, hard edges, or creases,
  3. Never collapsing thin tubes into degenerate 2-gons, lamina faces, or below
     their geometric minimum cross-section segments,
  4. Prioritizing longitudinal subdivision rings on tubular limbs over axial loops
     that reduce cross-sectional thickness,
  5. Evaluating chordal silhouette error on both global and local region/loop scales,
  6. Applying adaptive soft protection on region boundaries instead of hard-locking all seams,
  7. Respecting per-region triangle budgets and floor limits during batch selection.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

Vec3 = Tuple[float, float, float]
Edge = Tuple[int, int]


def _edge(a: int, b: int) -> Edge:
    return (a, b) if a < b else (b, a)


def _v_sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _v_add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _v_mul(a: Vec3, scalar: float) -> Vec3:
    return (a[0] * scalar, a[1] * scalar, a[2] * scalar)


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _length(v: Vec3) -> float:
    return math.sqrt(_dot(v, v))


def _normalize(v: Vec3) -> Vec3:
    norm = _length(v)
    if norm <= 1.0e-15:
        return (0.0, 0.0, 0.0)
    return (v[0] / norm, v[1] / norm, v[2] / norm)


def _point_segment_distance(point: Vec3, start: Vec3, end: Vec3) -> float:
    seg = _v_sub(end, start)
    seg_len_sq = _dot(seg, seg)
    if seg_len_sq <= 1.0e-24:
        return _length(_v_sub(point, start))
    t = max(0.0, min(1.0, _dot(_v_sub(point, start), seg) / seg_len_sq))
    proj = _v_add(start, _v_mul(seg, t))
    return _length(_v_sub(point, proj))


def _bbox_diagonal(points: Sequence[Vec3]) -> float:
    if not points:
        return 1.0
    mins = [min(p[i] for p in points) for i in range(3)]
    maxs = [max(p[i] for p in points) for i in range(3)]
    return max(1.0e-8, _length((maxs[0] - mins[0], maxs[1] - mins[1], maxs[2] - mins[2])))


def _polygon_normal(points: Sequence[Vec3], face: Sequence[int]) -> Vec3:
    if len(face) < 3:
        return (0.0, 0.0, 0.0)
    nx = ny = nz = 0.0
    count = len(face)
    for idx in range(count):
        p0 = points[face[idx]]
        p1 = points[face[(idx + 1) % count]]
        nx += (p0[1] - p1[1]) * (p0[2] + p1[2])
        ny += (p0[2] - p1[2]) * (p0[0] + p1[0])
        nz += (p0[0] - p1[0]) * (p0[1] + p1[1])
    return _normalize((nx, ny, nz))


def _triangle_count(faces: Sequence[Sequence[int]]) -> int:
    return sum(max(0, len(face) - 2) for face in faces)


def _safe_edge_set(raw_edges: Optional[Iterable[Iterable[int]]]) -> Set[Edge]:
    result: Set[Edge] = set()
    for pair in raw_edges or ():
        items = list(pair)
        if len(items) >= 2 and int(items[0]) != int(items[1]):
            result.add(_edge(int(items[0]), int(items[1])))
    return result


class _MeshTopology(object):
    """Lightweight read-only polygon topology index supporting quads, tris, and n-gons."""

    def __init__(
        self,
        vertices: Sequence[Sequence[float]],
        faces: Sequence[Sequence[int]],
        protected_edges: Optional[Mapping[str, Iterable[Iterable[int]]]] = None,
        face_regions: Optional[Sequence[str]] = None,
        region_metadata: Optional[Mapping[str, Mapping[str, Any]]] = None,
    ) -> None:
        self.points: List[Vec3] = [
            (float(p[0]), float(p[1]), float(p[2])) for p in vertices
        ]
        self.faces: List[Tuple[int, ...]] = [
            tuple(int(v) for v in face) for face in faces if len(face) >= 3
        ]
        self.bbox_diag = _bbox_diagonal(self.points)
        self.total_triangles = _triangle_count(self.faces)

        self.vertex_faces: List[List[int]] = [[] for _ in self.points]
        self.vertex_edges: List[Set[Edge]] = [set() for _ in self.points]
        self.edge_faces: Dict[Edge, List[int]] = {}
        self.face_edges: List[List[Edge]] = []

        for f_idx, face in enumerate(self.faces):
            f_edges: List[Edge] = []
            n = len(face)
            for i in range(n):
                u = face[i]
                w = face[(i + 1) % n]
                if u == w:
                    continue
                e = _edge(u, w)
                f_edges.append(e)
                self.edge_faces.setdefault(e, []).append(f_idx)
                self.vertex_edges[u].add(e)
                self.vertex_edges[w].add(e)
            for v in set(face):
                self.vertex_faces[v].append(f_idx)
            self.face_edges.append(f_edges)

        self.all_edges: Set[Edge] = set(self.edge_faces.keys())
        self.boundary_edges: Set[Edge] = {
            e for e, owners in self.edge_faces.items() if len(owners) == 1
        }
        self.non_manifold_edges: Set[Edge] = {
            e for e, owners in self.edge_faces.items() if len(owners) > 2
        }
        self.boundary_vertices: Set[int] = {
            v for e in self.boundary_edges for v in e
        }

        raw_protected = protected_edges or {}
        self.uv_edges = _safe_edge_set(raw_protected.get("uv"))
        self.material_edges = _safe_edge_set(raw_protected.get("material"))
        self.hard_edges = _safe_edge_set(raw_protected.get("hard_edge"))
        self.crease_edges = _safe_edge_set(raw_protected.get("crease"))

        # Identify region boundary edges: hard-lock only when constraints.lock_boundary is true;
        # otherwise apply adaptive soft protection to avoid excessive polygon clumping along borders.
        self.face_regions: List[str] = (
            [str(r) for r in face_regions]
            if face_regions is not None and len(face_regions) == len(self.faces)
            else []
        )
        self.region_metadata: Dict[str, Mapping[str, Any]] = dict(region_metadata or {})
        self.soft_region_boundary_edges: Set[Edge] = set()
        self.locked_region_boundary_edges: Set[Edge] = set()
        if self.face_regions:
            for e, owners in self.edge_faces.items():
                if len(owners) == 2:
                    r0 = self.face_regions[owners[0]]
                    r1 = self.face_regions[owners[1]]
                    if r0 and r1 and r0 != r1:
                        lock0 = bool((self.region_metadata.get(r0) or {}).get("lock_boundary", False))
                        lock1 = bool((self.region_metadata.get(r1) or {}).get("lock_boundary", False))
                        if lock0 or lock1:
                            self.locked_region_boundary_edges.add(e)
                        else:
                            self.soft_region_boundary_edges.add(e)

        self.locked_edges: Set[Edge] = (
            set(self.boundary_edges)
            | set(self.non_manifold_edges)
            | self.uv_edges
            | self.material_edges
            | self.hard_edges
            | self.crease_edges
            | self.locked_region_boundary_edges
        )

    def other_vertex(self, e: Edge, v: int) -> int:
        return e[1] if e[0] == v else e[0]

    def next_loop_edge_at_vertex(self, e_in: Edge, v: int) -> Optional[Tuple[Edge, Edge, Edge]]:
        """Given incoming edge ``e_in`` at interior valence-4 quad vertex ``v``,
        return ``(e_out, transverse_1, transverse_2)`` or None if ``v`` is a pole/boundary.
        """
        if v in self.boundary_vertices:
            return None
        inc_edges = self.vertex_edges[v]
        inc_faces = self.vertex_faces[v]
        if len(inc_edges) != 4 or len(inc_faces) != 4:
            return None
        if any(len(self.faces[f_idx]) != 4 for f_idx in inc_faces):
            return None

        adj_faces = self.edge_faces.get(e_in) or []
        if len(adj_faces) != 2:
            return None

        transverse: List[Edge] = []
        for f_idx in adj_faces:
            for fe in self.face_edges[f_idx]:
                if fe != e_in and (fe[0] == v or fe[1] == v):
                    transverse.append(fe)
        if len(transverse) != 2 or transverse[0] == transverse[1]:
            return None

        remaining = [
            cand
            for cand in inc_edges
            if cand != e_in and cand != transverse[0] and cand != transverse[1]
        ]
        if len(remaining) != 1:
            return None
        return remaining[0], transverse[0], transverse[1]

    def trace_transverse_ring_length(
        self,
        start_vertex: int,
        first_transverse_edge: Edge,
        max_steps: int = 48,
    ) -> Optional[int]:
        """Trace a closed quad loop starting along a transverse edge to measure tube circumference.

        If deleting an axial loop on a tube, tracing transversally around the tube
        returns the current number of cross-section segments (e.g. 8 for an 8-sided arm).
        Returns ``None`` if the transverse trace is open or exceeds ``max_steps``.

        Args:
            start_vertex: Loop vertex where the transverse trace begins.
            first_transverse_edge: One transverse edge incident to ``start_vertex``.
            max_steps: Maximum edges to traverse before giving up.

        Returns:
            Number of edges in the closed transverse ring, or ``None``.
        """
        curr_edge = first_transverse_edge
        curr_vert = self.other_vertex(first_transverse_edge, start_vertex)
        steps = 1
        visited_verts: Set[int] = {start_vertex, curr_vert}

        while steps < max_steps:
            step = self.next_loop_edge_at_vertex(curr_edge, curr_vert)
            if step is None:
                return None
            next_edge = step[0]
            next_vert = self.other_vertex(next_edge, curr_vert)
            steps += 1
            if next_vert == start_vertex:
                return steps
            if next_vert in visited_verts:
                return None
            visited_verts.add(next_vert)
            curr_edge = next_edge
            curr_vert = next_vert
        return None


def _merged_quad_vertices(
    face_a: Tuple[int, ...],
    face_b: Tuple[int, ...],
    shared_edge: Edge,
) -> Optional[Tuple[int, int, int, int]]:
    """Return ordered 4 surviving vertices when two quads sharing ``shared_edge`` merge."""
    if len(face_a) != 4 or len(face_b) != 4:
        return None
    u, v = shared_edge

    def oriented_other_two(quad: Tuple[int, ...], first: int, second: int) -> Optional[Tuple[int, int]]:
        for idx in range(4):
            if quad[idx] == first and quad[(idx + 1) % 4] == second:
                return quad[(idx + 2) % 4], quad[(idx + 3) % 4]
        return None

    pair_a = oriented_other_two(face_a, u, v)
    pair_b = oriented_other_two(face_b, v, u)
    if pair_a is None or pair_b is None:
        pair_a = oriented_other_two(face_a, v, u)
        pair_b = oriented_other_two(face_b, u, v)
    if pair_a is None or pair_b is None:
        return None
    merged = (pair_a[0], pair_a[1], pair_b[0], pair_b[1])
    if len(set(merged)) != 4:
        return None
    return merged


def _compute_loop_local_geometry(
    points: Sequence[Vec3],
    ordered_verts: Sequence[int],
    transverse_vectors: Sequence[Vec3],
) -> Dict[str, float]:
    """Compute local radius, circumference, and transverse alignment of a closed loop.

    Args:
        points: Mesh vertex coordinates.
        ordered_verts: Vertices along the closed edge loop.
        transverse_vectors: Vectors ``p(u2) - p(u1)`` across each loop vertex.

    Returns:
        Dictionary with ``loop_radius``, ``loop_perimeter``, ``transverse_alignment``,
        and ``mean_span``.
    """
    n = max(1, len(ordered_verts))
    cx = sum(points[v][0] for v in ordered_verts) / float(n)
    cy = sum(points[v][1] for v in ordered_verts) / float(n)
    cz = sum(points[v][2] for v in ordered_verts) / float(n)
    centroid = (cx, cy, cz)

    radii = [_length(_v_sub(points[v], centroid)) for v in ordered_verts]
    loop_radius = sum(radii) / float(len(radii)) if radii else 0.0

    perimeter = 0.0
    for idx in range(len(ordered_verts)):
        p0 = points[ordered_verts[idx]]
        p1 = points[ordered_verts[(idx + 1) % len(ordered_verts)]]
        perimeter += _length(_v_sub(p1, p0))

    # Measure how parallel the transverse vectors are (high ~1.0 for longitudinal rings
    # on a tube; low for axial loops whose transverse vectors wrap around the circumference).
    unit_vecs = [_normalize(tv) for tv in transverse_vectors if _length(tv) > 1.0e-12]
    alignment = 0.0
    if unit_vecs:
        ref = unit_vecs[0]
        # Align signs with reference so opposite winding doesn't cancel
        sum_x = sum_y = sum_z = 0.0
        for uv in unit_vecs:
            sign = 1.0 if _dot(uv, ref) >= 0.0 else -1.0
            sum_x += sign * uv[0]
            sum_y += sign * uv[1]
            sum_z += sign * uv[2]
        alignment = _length((sum_x, sum_y, sum_z)) / float(len(unit_vecs))

    spans = [_length(tv) for tv in transverse_vectors]
    mean_span = sum(spans) / float(len(spans)) if spans else 0.0
    return {
        "loop_radius": loop_radius,
        "loop_perimeter": perimeter,
        "transverse_alignment": alignment,
        "mean_span": mean_span,
    }


def _classify_tubular_loop(
    topo: _MeshTopology,
    ordered_verts: Sequence[int],
    transverse_pairs: Sequence[Tuple[Edge, Edge]],
    local_geom: Mapping[str, float],
    region_meta: Optional[Mapping[str, Any]],
) -> Dict[str, Any]:
    """Classify whether a loop on a thin/tubular region is a longitudinal ring or axial edge.

    Longitudinal rings encircle the tube cross-section (deleting them reduces lengthwise
    subdivision while preserving thickness). Axial loops run along the tube length
    (deleting them reduces cross-section sides and risks collapsing thin limbs).

    Args:
        topo: Mesh topology index.
        ordered_verts: Ordered vertices on the candidate loop.
        transverse_pairs: Transverse edge pairs at each loop vertex.
        local_geom: Output of ``_compute_loop_local_geometry``.
        region_meta: Dominant region metadata (diameter_median, elongation, etc.).

    Returns:
        Dictionary with ``loop_orientation`` (``"longitudinal_ring"``, ``"axial_cross_section"``,
        or ``"general"``), ``cross_section_segments`` (int or None), and ``blocked_by_min_section``.
    """
    meta = region_meta or {}
    elongation = float(meta.get("elongation", 1.0) or 1.0)
    min_section = int(meta.get("min_cross_section_segments", 0) or 0)
    role = str(meta.get("role", "core"))
    diameter = float(meta.get("diameter_median", 0.0) or 0.0)

    is_tubular = (elongation >= 1.5) or (min_section >= 4) or (role in ("protrusion", "segment"))
    if not is_tubular:
        return {
            "loop_orientation": "general",
            "cross_section_segments": None,
            "blocked_by_min_section": False,
        }

    # Sample transverse ring lengths at up to 3 vertices along the loop.
    sample_indices = sorted({0, len(ordered_verts) // 3, (2 * len(ordered_verts)) // 3})
    ring_lengths: List[int] = []
    for idx in sample_indices:
        v_id = ordered_verts[idx]
        t1 = transverse_pairs[idx][0]
        ring_len = topo.trace_transverse_ring_length(v_id, t1, max_steps=32)
        if ring_len is not None:
            ring_lengths.append(ring_len)

    alignment = local_geom["transverse_alignment"]
    loop_diameter = 2.0 * local_geom["loop_radius"]

    # Case 1: Transverse trace closes in a short ring around the tube -> this loop is axial!
    # Deleting this loop directly removes one cross-section side from every transverse ring.
    if ring_lengths:
        min_ring = min(ring_lengths)
        required = max(4, min_section) if min_section > 0 else 4
        is_shorter_transverse = min_ring < len(ordered_verts)
        is_wrapped_equal = (min_ring == len(ordered_verts)) and (alignment < 0.78)
        if is_shorter_transverse or is_wrapped_equal:
            return {
                "loop_orientation": "axial_cross_section",
                "cross_section_segments": min_ring,
                "blocked_by_min_section": min_ring <= required,
            }

    # Case 2: Loop itself encircles the tube cross-section (transverse edges are parallel along axis,
    # and loop diameter is consistent with the part's local diameter).
    diameter_match = (diameter <= 1.0e-8) or (loop_diameter <= diameter * 1.65)
    if alignment >= 0.72 and diameter_match:
        return {
            "loop_orientation": "longitudinal_ring",
            "cross_section_segments": len(ordered_verts),
            "blocked_by_min_section": False,
        }

    return {
        "loop_orientation": "general",
        "cross_section_segments": min(ring_lengths) if ring_lengths else None,
        "blocked_by_min_section": False,
    }


def extract_region_metadata_map(
    region_contract: Optional[Mapping[str, Any]],
) -> Dict[str, Dict[str, Any]]:
    """Build a lightweight lookup of per-region geometric and protection descriptors.

    Args:
        region_contract: Optional ``ai_lod.region_contract`` v1 document.

    Returns:
        Mapping of ``region_id`` to normalized metadata dictionary.
    """
    if not region_contract:
        return {}
    result: Dict[str, Dict[str, Any]] = {}
    for region in region_contract.get("regions") or []:
        if not region.get("partition"):
            continue
        rid = str(region.get("region_id", ""))
        if not rid:
            continue
        desc = region.get("descriptors") or {}
        cons = region.get("constraints") or {}
        sem = region.get("semantic") or {}
        imp_map = sem.get("importance") or {}
        imp_vals = [float(v) for v in imp_map.values()] if imp_map else [0.5]
        result[rid] = {
            "role": str(region.get("role", "core")),
            "diameter_median": float(desc.get("diameter_median", 0.0) or 0.0),
            "elongation": float(desc.get("elongation", 1.0) or 1.0),
            "min_cross_section_segments": int(cons.get("min_cross_section_segments", 0) or 0),
            "lock_boundary": bool(cons.get("lock_boundary", False)),
            "importance_peak": max(imp_vals) if imp_vals else 0.5,
            "protection_policy": str(sem.get("protection_policy", "balanced")),
        }
    return result


def discover_removable_quad_loops(
    vertices: Sequence[Sequence[float]],
    faces: Sequence[Sequence[int]],
    vertex_weights: Optional[Sequence[float]] = None,
    protected_edges: Optional[Mapping[str, Iterable[Iterable[int]]]] = None,
    *,
    semantic_scale: float = 0.35,
    max_chord_error_ratio: float = 0.055,
    local_scale_weight: float = 0.45,
    max_local_chord_error_ratio: Optional[float] = None,
    face_regions: Optional[Sequence[str]] = None,
    region_metadata: Optional[Mapping[str, Mapping[str, Any]]] = None,
    region_boundary_penalty: float = 0.08,
) -> List[Dict[str, Any]]:
    """Discover and score all topology-safe closed quad edge loops on the mesh.

    Evaluates each loop using both global bbox-normalized and local-scale-normalized
    chordal error, protects minimum cross-section segments on tubular parts, favors
    longitudinal subdivision rings on limbs, and applies adaptive soft penalties on
    non-locked region boundaries.

    Args:
        vertices: World-space vertex coordinates.
        faces: Polygon vertex index tuples.
        vertex_weights: Optional per-vertex protection weights in ``[0, 1]``.
        protected_edges: Optional mapping of hard-locked edge categories
            (``uv``, ``material``, ``hard_edge``, ``crease``).
        semantic_scale: Multiplier for semantic protection cost.
        max_chord_error_ratio: Maximum allowed global chord error divided by ``bbox_diag``.
        local_scale_weight: Blend weight for local-scale chord error in ``geometric_error``.
        max_local_chord_error_ratio: Optional upper limit on chord error divided by local
            diameter/loop scale. Defaults to ``max(0.32, max_chord_error_ratio * 4.5)``.
        face_regions: Optional region ID per polygon (length == ``len(faces)``).
        region_metadata: Optional per-region metadata from ``extract_region_metadata_map``.
        region_boundary_penalty: Soft cost penalty when a loop lies on or crosses an
            unlocked region boundary.

    Returns:
        Sorted list of candidate loop dictionaries ordered from lowest to highest cost.
    """
    topo = _MeshTopology(
        vertices,
        faces,
        protected_edges=protected_edges,
        face_regions=face_regions,
        region_metadata=region_metadata,
    )
    v_weights = [
        max(0.0, min(1.0, float(w)))
        for w in (vertex_weights if vertex_weights is not None else [0.0] * len(topo.points))
    ]
    if len(v_weights) < len(topo.points):
        v_weights.extend([0.0] * (len(topo.points) - len(v_weights)))

    effective_max_local = (
        float(max_local_chord_error_ratio)
        if max_local_chord_error_ratio is not None
        else max(0.32, float(max_chord_error_ratio) * 4.5)
    )

    visited_edges: Set[Edge] = set()
    candidates: List[Dict[str, Any]] = []

    for start_edge in sorted(topo.all_edges):
        if start_edge in visited_edges or start_edge in topo.locked_edges:
            continue
        adj = topo.edge_faces.get(start_edge) or []
        if len(adj) != 2:
            continue
        if len(topo.faces[adj[0]]) != 4 or len(topo.faces[adj[1]]) != 4:
            continue

        loop_edges: List[Edge] = [start_edge]
        loop_vertices: List[int] = [start_edge[0], start_edge[1]]
        transverse_pairs: List[Tuple[Edge, Edge]] = []

        curr_edge = start_edge
        curr_vert = start_edge[1]
        closed = False
        aborted = False

        while len(loop_edges) <= len(topo.all_edges):
            step = topo.next_loop_edge_at_vertex(curr_edge, curr_vert)
            if step is None:
                aborted = True
                break
            next_edge, t1, t2 = step
            transverse_pairs.append((t1, t2))
            if next_edge == start_edge or next_edge in topo.locked_edges:
                aborted = True
                break
            next_adj = topo.edge_faces.get(next_edge) or []
            if len(next_adj) != 2 or any(len(topo.faces[f]) != 4 for f in next_adj):
                aborted = True
                break
            next_vert = topo.other_vertex(next_edge, curr_vert)
            if next_vert == start_edge[0]:
                loop_edges.append(next_edge)
                close_step = topo.next_loop_edge_at_vertex(next_edge, start_edge[0])
                if close_step is None or close_step[0] != start_edge:
                    aborted = True
                    break
                transverse_pairs.append((close_step[1], close_step[2]))
                closed = True
                break
            if next_vert in loop_vertices:
                aborted = True
                break
            loop_edges.append(next_edge)
            loop_vertices.append(next_vert)
            curr_edge = next_edge
            curr_vert = next_vert

        for e in loop_edges:
            visited_edges.add(e)

        if aborted or not closed or len(loop_edges) < 3:
            continue

        ordered_verts = loop_vertices[1:] + [loop_vertices[0]]
        if len(ordered_verts) != len(loop_edges) or len(transverse_pairs) != len(loop_edges):
            continue
        loop_vert_set = set(ordered_verts)
        if len(loop_vert_set) != len(ordered_verts):
            continue

        # Validate strip faces: must be 2 * len(loop_edges) distinct quads
        strip_faces: Set[int] = set()
        normal_ok = True
        dihedral_angles: List[float] = []
        region_triangle_deltas: Dict[str, int] = {}

        for e in loop_edges:
            f_pair = topo.edge_faces[e]
            strip_faces.update(f_pair)
            merged_q = _merged_quad_vertices(topo.faces[f_pair[0]], topo.faces[f_pair[1]], e)
            if merged_q is None:
                normal_ok = False
                break
            n0 = _polygon_normal(topo.points, topo.faces[f_pair[0]])
            n1 = _polygon_normal(topo.points, topo.faces[f_pair[1]])
            n_before = _normalize(_v_add(n0, n1))
            n_after = _polygon_normal(topo.points, merged_q)
            if _length(n0) > 1.0e-6 and _length(n1) > 1.0e-6:
                dihedral_angles.append(max(0.0, 1.0 - _dot(n0, n1)))
            if _length(n_before) > 1.0e-6 and _length(n_after) > 1.0e-6:
                if _dot(n_before, n_after) < 0.2:
                    normal_ok = False
                    break
            # Merging 2 quads into 1 quad removes 2 triangles total (1 per side face)
            if topo.face_regions:
                r0 = topo.face_regions[f_pair[0]]
                r1 = topo.face_regions[f_pair[1]]
                if r0:
                    region_triangle_deltas[r0] = region_triangle_deltas.get(r0, 0) + 1
                if r1:
                    region_triangle_deltas[r1] = region_triangle_deltas.get(r1, 0) + 1

        if not normal_ok or len(strip_faces) != 2 * len(loop_edges):
            continue

        # Validate transverse collapse safety
        chord_errors: List[float] = []
        span_lengths: List[float] = []
        transverse_vectors: List[Vec3] = []
        transverse_neighbor_verts: Set[int] = set()
        transverse_safe = True

        seam_or_mat = topo.uv_edges | topo.material_edges
        hard_or_crease = topo.hard_edges | topo.crease_edges

        for v_id, (t1, t2) in zip(ordered_verts, transverse_pairs):
            u1 = topo.other_vertex(t1, v_id)
            u2 = topo.other_vertex(t2, v_id)
            if u1 == u2 or u1 in loop_vert_set or u2 in loop_vert_set:
                transverse_safe = False
                break
            if _edge(u1, u2) in topo.all_edges:
                transverse_safe = False
                break
            if (t1 in seam_or_mat) != (t2 in seam_or_mat):
                transverse_safe = False
                break
            if (t1 in hard_or_crease) != (t2 in hard_or_crease):
                transverse_safe = False
                break

            transverse_neighbor_verts.add(u1)
            transverse_neighbor_verts.add(u2)
            p_v = topo.points[v_id]
            p_u1 = topo.points[u1]
            p_u2 = topo.points[u2]
            chord_errors.append(_point_segment_distance(p_v, p_u1, p_u2))
            tv = _v_sub(p_u2, p_u1)
            transverse_vectors.append(tv)
            span_lengths.append(_length(tv))

        if not transverse_safe or not chord_errors:
            continue

        # Determine dominant region for local scale and tubular classification
        dominant_region = ""
        dominant_meta: Optional[Mapping[str, Any]] = None
        if region_triangle_deltas:
            dominant_region = max(
                sorted(region_triangle_deltas.keys()),
                key=lambda rid: region_triangle_deltas[rid],
            )
            dominant_meta = topo.region_metadata.get(dominant_region)

        local_geom = _compute_loop_local_geometry(topo.points, ordered_verts, transverse_vectors)
        tubular = _classify_tubular_loop(
            topo, ordered_verts, transverse_pairs, local_geom, dominant_meta
        )
        if tubular["blocked_by_min_section"]:
            continue

        # Global chord error (backward-compatible)
        max_chord = max(chord_errors) / topo.bbox_diag
        mean_chord = (sum(chord_errors) / float(len(chord_errors))) / topo.bbox_diag
        if max_chord > max_chord_error_ratio:
            continue

        # Local-scale chord error: normalized by region diameter or loop scale so thin limbs
        # are evaluated on their own thickness rather than whole-body bbox diagonal.
        region_diam = float((dominant_meta or {}).get("diameter_median", 0.0) or 0.0)
        loop_scale = max(2.0 * local_geom["loop_radius"], local_geom["mean_span"], 1.0e-8)
        if region_diam > 1.0e-8:
            local_scale = min(region_diam, loop_scale)
        else:
            local_scale = loop_scale
        local_scale = max(local_scale, topo.bbox_diag * 1.0e-4)

        local_max_chord = max(chord_errors) / local_scale
        local_mean_chord = (sum(chord_errors) / float(len(chord_errors))) / local_scale
        if local_max_chord > effective_max_local:
            continue

        global_geom_error = 0.65 * max_chord + 0.35 * mean_chord
        local_geom_error = 0.65 * local_max_chord + 0.35 * local_mean_chord
        # Scale local error down by 0.25 to match global_geom_error magnitude while still
        # strongly penalizing thin-limb collapse.
        lw = max(0.0, min(1.0, float(local_scale_weight)))
        geom_error = (1.0 - lw) * global_geom_error + lw * (0.25 * local_geom_error)
        mean_span = local_geom["mean_span"] / topo.bbox_diag

        # Tubular orientation adjustment: prefer removing excess longitudinal rings,
        # strongly penalize axial loops that thin out cross-sections.
        orientation = tubular["loop_orientation"]
        tubular_adjustment = 0.0
        if orientation == "longitudinal_ring":
            # Reward removing flat lengthwise subdivision rings on tubular limbs.
            flatness = max(0.0, 1.0 - min(1.0, local_max_chord * 4.0))
            tubular_adjustment = -0.025 * flatness
        elif orientation == "axial_cross_section":
            segs = tubular.get("cross_section_segments") or 8
            min_segs = max(4, int((dominant_meta or {}).get("min_cross_section_segments", 4) or 4))
            margin = max(1, segs - min_segs)
            tubular_adjustment = 0.22 + (0.25 / float(margin))

        # Adaptive soft region boundary protection: scales with crease sharpness and
        # importance contrast across the border, without hard-locking flat borders.
        boundary_hits = sum(1 for e in loop_edges if e in topo.soft_region_boundary_edges)
        boundary_ratio = boundary_hits / float(len(loop_edges))
        boundary_cost = 0.0
        if boundary_ratio > 0.0:
            mean_dihedral = (
                sum(dihedral_angles) / float(len(dihedral_angles)) if dihedral_angles else 0.0
            )
            # Contrast across boundary regions
            imp_values = [
                float((topo.region_metadata.get(rid) or {}).get("importance_peak", 0.5))
                for rid in region_triangle_deltas
            ]
            contrast = (max(imp_values) - min(imp_values)) if len(imp_values) >= 2 else 0.0
            adaptive_factor = 0.35 + 0.65 * min(1.0, mean_dihedral * 2.5 + contrast)
            boundary_cost = float(region_boundary_penalty) * boundary_ratio * adaptive_factor

        loop_w = [v_weights[v_id] for v_id in ordered_verts]
        max_sem = max(loop_w)
        mean_sem = sum(loop_w) / float(len(loop_w))
        sem_score = 0.65 * max_sem + 0.35 * mean_sem
        landmark_boost = 0.35 * max(0.0, (max_sem - 0.80) / 0.20) if semantic_scale > 0.0 else 0.0
        sem_penalty = float(semantic_scale) * sem_score + landmark_boost

        total_cost = max(
            0.0,
            geom_error + 0.12 * mean_span + sem_penalty + tubular_adjustment + boundary_cost,
        )

        candidates.append(
            {
                "edges": list(loop_edges),
                "vertices": list(ordered_verts),
                "strip_faces": sorted(strip_faces),
                "transverse_vertices": sorted(transverse_neighbor_verts),
                "triangles_removed": 2 * len(loop_edges),
                "quads_removed": len(loop_edges),
                "cost": round(total_cost, 8),
                "geometric_error": round(geom_error, 8),
                "global_chord_ratio": round(max_chord, 8),
                "max_chord_ratio": round(max_chord, 8),
                "local_chord_ratio": round(local_max_chord, 8),
                "local_scale": round(local_scale, 8),
                "semantic_score": round(sem_score, 6),
                "max_vertex_weight": round(max_sem, 6),
                "dominant_region": dominant_region,
                "region_triangle_deltas": region_triangle_deltas,
                "loop_orientation": orientation,
                "cross_section_segments": tubular.get("cross_section_segments"),
                "boundary_ratio": round(boundary_ratio, 4),
            }
        )

    candidates.sort(
        key=lambda item: (
            item["cost"],
            item["geometric_error"],
            item["max_vertex_weight"],
            tuple(item["edges"][0]),
        )
    )
    return candidates


def select_independent_loop_batch(
    candidates: Sequence[Mapping[str, Any]],
    current_triangles: int,
    target_triangles: int,
    *,
    region_current_triangles: Optional[Mapping[str, int]] = None,
    region_target_triangles: Optional[Mapping[str, int]] = None,
    region_floor_triangles: Optional[Mapping[str, int]] = None,
) -> List[Dict[str, Any]]:
    """Select a batch of mutually non-overlapping quad loops toward ``target_triangles``.

    Ensures topological disjointness (no adjacent strips deleted in the same pass)
    and respects per-region triangle floors and targets when budget tracking maps
    are provided.

    Args:
        candidates: Candidate loops sorted by cost from ``discover_removable_quad_loops``.
        current_triangles: Current total mesh triangle count.
        target_triangles: Desired total triangle count.
        region_current_triangles: Optional live triangle count per region.
        region_target_triangles: Optional target triangle count per region.
        region_floor_triangles: Optional hard floor triangle count per region.

    Returns:
        Selected mutually-independent loop batch.
    """
    remaining = int(current_triangles)
    target = max(4, int(target_triangles))
    if remaining <= target:
        return []

    track_regions = bool(region_current_triangles and (region_target_triangles or region_floor_triangles))
    live_regions: Dict[str, int] = (
        {str(k): int(v) for k, v in region_current_triangles.items()} if track_regions else {}
    )
    reg_targets = {str(k): int(v) for k, v in (region_target_triangles or {}).items()}
    reg_floors = {str(k): int(v) for k, v in (region_floor_triangles or {}).items()}

    selected: List[Dict[str, Any]] = []
    occupied_faces: Set[int] = set()
    occupied_loop_vertices: Set[int] = set()
    occupied_transverse_vertices: Set[int] = set()

    for cand in candidates:
        removed = int(cand["triangles_removed"])
        if removed <= 0:
            continue
        after = remaining - removed
        if after < 4:
            continue
        if abs(after - target) > abs(remaining - target):
            continue

        # Budget & floor guard: never push any region below its floor or target budget.
        deltas = cand.get("region_triangle_deltas") or {}
        if track_regions and deltas:
            violates = False
            for rid, delta in deltas.items():
                if rid not in live_regions:
                    continue
                after_reg = live_regions[rid] - int(delta)
                floor_lim = reg_floors.get(rid, 0)
                target_lim = reg_targets.get(rid, 0)
                hard_lim = max(floor_lim, target_lim)
                if after_reg < hard_lim:
                    violates = True
                    break
            if violates:
                continue

        c_faces = set(cand["strip_faces"])
        c_verts = set(cand["vertices"])
        c_trans = set(cand["transverse_vertices"])

        if c_faces & occupied_faces:
            continue
        if c_verts & (occupied_loop_vertices | occupied_transverse_vertices):
            continue
        if c_trans & occupied_loop_vertices:
            continue

        selected.append(dict(cand))
        occupied_faces.update(c_faces)
        occupied_loop_vertices.update(c_verts)
        occupied_transverse_vertices.update(c_trans)
        remaining = after
        if track_regions and deltas:
            for rid, delta in deltas.items():
                if rid in live_regions:
                    live_regions[rid] = max(0, live_regions[rid] - int(delta))
        if remaining <= target:
            break

    return selected
