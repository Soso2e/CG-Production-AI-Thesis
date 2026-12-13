# -*- coding: utf-8 -*-
"""topology カテゴリ内の共有ヘルパー関数.

このファイルは _ で始まるためローダーのスキャン対象外です。
各チェックファイルから import して使用してください。
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
import math
import re
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

import maya.cmds as cmds


def _get_om2():
    """Return maya.api.OpenMaya when running inside Maya, else None."""
    try:
        import maya.api.OpenMaya as om2
        return om2
    except Exception:
        return None


def get_mesh_dag_path(mesh: str):
    """Resolve a mesh node name to an OpenMaya MDagPath, or None if unavailable."""
    om2 = _get_om2()
    if om2 is None:
        return None
    try:
        sel = om2.MSelectionList()
        sel.add(mesh)
        return sel.getDagPath(0)
    except Exception:
        return None


def find_ngon_faces_om2(mesh: str) -> Optional[List[int]]:
    """Return face indices with >4 vertices via OpenMaya, or None if unavailable."""
    om2 = _get_om2()
    dag = get_mesh_dag_path(mesh) if om2 is not None else None
    if om2 is None or dag is None:
        return None
    fn_mesh = om2.MFnMesh(dag)
    polygon_counts, _ = fn_mesh.getVertices()
    return [idx for idx, count in enumerate(polygon_counts) if count > 4]


def find_open_edges_om2(mesh: str) -> Optional[List[int]]:
    """Return boundary (open) edge indices via OpenMaya, or None if unavailable."""
    om2 = _get_om2()
    dag = get_mesh_dag_path(mesh) if om2 is not None else None
    if om2 is None or dag is None:
        return None
    result: List[int] = []
    it = om2.MItMeshEdge(dag)
    while not it.isDone():
        if it.onBoundary():
            result.append(it.index())
        it.next()
    return result


def find_pole_vertices_om2(mesh: str, threshold: int = 5) -> Optional[List[int]]:
    """Return vertex indices with connected edge count > threshold via OpenMaya."""
    om2 = _get_om2()
    dag = get_mesh_dag_path(mesh) if om2 is not None else None
    if om2 is None or dag is None:
        return None
    result: List[int] = []
    it = om2.MItMeshVertex(dag)
    while not it.isDone():
        if it.numConnectedEdges() > threshold:
            result.append(it.index())
        it.next()
    return result


def find_isolated_vertices_om2(mesh: str) -> Optional[List[int]]:
    """Return vertex indices with 0 connected edges via OpenMaya."""
    om2 = _get_om2()
    dag = get_mesh_dag_path(mesh) if om2 is not None else None
    if om2 is None or dag is None:
        return None
    result: List[int] = []
    it = om2.MItMeshVertex(dag)
    while not it.isDone():
        if it.numConnectedEdges() == 0:
            result.append(it.index())
        it.next()
    return result


def find_zero_length_edges_om2(mesh: str, tolerance: float = 1e-8) -> Optional[List[int]]:
    """Return edge indices whose world-space length <= tolerance via OpenMaya."""
    om2 = _get_om2()
    dag = get_mesh_dag_path(mesh) if om2 is not None else None
    if om2 is None or dag is None:
        return None
    fn_mesh = om2.MFnMesh(dag)
    points = fn_mesh.getPoints(om2.MSpace.kWorld)
    tol_sq = tolerance * tolerance
    result: List[int] = []
    it = om2.MItMeshEdge(dag)
    while not it.isDone():
        p0 = points[it.vertexId(0)]
        p1 = points[it.vertexId(1)]
        dx = p0.x - p1.x
        dy = p0.y - p1.y
        dz = p0.z - p1.z
        if dx * dx + dy * dy + dz * dz <= tol_sq:
            result.append(it.index())
        it.next()
    return result


def find_zero_area_faces_om2(mesh: str, tolerance: float = 1e-8) -> Optional[List[int]]:
    """Return face indices whose world-space area <= tolerance via OpenMaya."""
    om2 = _get_om2()
    dag = get_mesh_dag_path(mesh) if om2 is not None else None
    if om2 is None or dag is None:
        return None
    result: List[int] = []
    it = om2.MItMeshPolygon(dag)
    while not it.isDone():
        if it.getArea(om2.MSpace.kWorld) <= tolerance:
            result.append(it.index())
        it.next()
    return result


def get_mesh_points_and_edges_om2(
    mesh: str,
) -> Optional[Tuple[List[Tuple[float, float, float]], List[Tuple[int, int]]]]:
    """Bulk-fetch world-space vertex positions and edge vertex pairs via OpenMaya."""
    om2 = _get_om2()
    dag = get_mesh_dag_path(mesh) if om2 is not None else None
    if om2 is None or dag is None:
        return None
    fn_mesh = om2.MFnMesh(dag)
    raw_points = fn_mesh.getPoints(om2.MSpace.kWorld)
    points = [(float(p.x), float(p.y), float(p.z)) for p in raw_points]
    edges: List[Tuple[int, int]] = []
    it = om2.MItMeshEdge(dag)
    while not it.isDone():
        edges.append((it.vertexId(0), it.vertexId(1)))
        it.next()
    return points, edges


def find_t_vertices_fast(
    points: Sequence[Sequence[float]],
    edge_endpoints: Iterable[Tuple[int, int]],
    epsilon: float = 1e-6,
) -> Set[int]:
    """Detect candidate T-vertices in near-linear time using 3D spatial hashing + X-bisect fallback."""
    n_verts = len(points)
    edges = list(edge_endpoints)
    if n_verts < 3 or not edges:
        return set()

    # Estimate a good spatial grid cell size from sampled edge lengths.
    step = max(1, len(edges) // 256)
    sample_lengths: List[float] = []
    for idx in range(0, len(edges), step):
        v0, v1 = edges[idx]
        p0, p1 = points[v0], points[v1]
        dx = p1[0] - p0[0]
        dy = p1[1] - p0[1]
        dz = p1[2] - p0[2]
        len_sq = dx * dx + dy * dy + dz * dz
        if len_sq > 1e-16:
            sample_lengths.append(math.sqrt(len_sq))
    if not sample_lengths:
        return set()
    sample_lengths.sort()
    median_len = sample_lengths[len(sample_lengths) // 2]
    cell_size = max(median_len * 2.0, epsilon * 100.0, 1e-4)
    inv_cell = 1.0 / cell_size
    floor = math.floor

    grid: Dict[Tuple[int, int, int], List[int]] = {}
    for v_idx, pt in enumerate(points):
        key = (floor(pt[0] * inv_cell), floor(pt[1] * inv_cell), floor(pt[2] * inv_cell))
        bucket = grid.get(key)
        if bucket is None:
            grid[key] = [v_idx]
        else:
            bucket.append(v_idx)

    # Lazy X-sorted index used only if an edge spans too many grid cells.
    xs_sorted: Optional[List[float]] = None
    vs_sorted: Optional[List[int]] = None

    found: Set[int] = set()
    eps_sq = epsilon * epsilon

    for v0, v1 in edges:
        p0 = points[v0]
        p1 = points[v1]
        abx = p1[0] - p0[0]
        aby = p1[1] - p0[1]
        abz = p1[2] - p0[2]
        ab_len_sq = abx * abx + aby * aby + abz * abz
        if ab_len_sq <= 1e-16:
            continue

        min_x = (p0[0] if p0[0] < p1[0] else p1[0]) - epsilon
        max_x = (p1[0] if p0[0] < p1[0] else p0[0]) + epsilon
        min_y = (p0[1] if p0[1] < p1[1] else p1[1]) - epsilon
        max_y = (p1[1] if p0[1] < p1[1] else p0[1]) + epsilon
        min_z = (p0[2] if p0[2] < p1[2] else p1[2]) - epsilon
        max_z = (p1[2] if p0[2] < p1[2] else p0[2]) + epsilon

        ix0, ix1 = floor(min_x * inv_cell), floor(max_x * inv_cell)
        iy0, iy1 = floor(min_y * inv_cell), floor(max_y * inv_cell)
        iz0, iz1 = floor(min_z * inv_cell), floor(max_z * inv_cell)
        span_cells = (ix1 - ix0 + 1) * (iy1 - iy0 + 1) * (iz1 - iz0 + 1)

        if span_cells <= 64:
            candidates: List[int] = []
            for ix in range(ix0, ix1 + 1):
                for iy in range(iy0, iy1 + 1):
                    for iz in range(iz0, iz1 + 1):
                        bucket = grid.get((ix, iy, iz))
                        if bucket:
                            candidates.extend(bucket)
        else:
            if xs_sorted is None:
                paired = sorted((points[i][0], i) for i in range(n_verts))
                xs_sorted = [item[0] for item in paired]
                vs_sorted = [item[1] for item in paired]
            lo = bisect_left(xs_sorted, min_x)
            hi = bisect_right(xs_sorted, max_x)
            candidates = vs_sorted[lo:hi]  # type: ignore[index]

        for v_idx in candidates:
            if v_idx == v0 or v_idx == v1 or v_idx in found:
                continue
            pt = points[v_idx]
            px, py, pz = pt[0], pt[1], pt[2]
            if px < min_x or px > max_x or py < min_y or py > max_y or pz < min_z or pz > max_z:
                continue
            apx = px - p0[0]
            apy = py - p0[1]
            apz = pz - p0[2]
            parameter = (apx * abx + apy * aby + apz * abz) / ab_len_sq
            if parameter <= 1e-8 or parameter >= 1.0 - 1e-8:
                continue
            cx = aby * apz - abz * apy
            cy = abz * apx - abx * apz
            cz = abx * apy - aby * apx
            if (cx * cx + cy * cy + cz * cz) < eps_sq * ab_len_sq:
                found.add(v_idx)

    return found


def get_mesh_in_scene() -> list[str]:
    """非中間メッシュシェイプのフルパス一覧を返す."""
    from framework.scope import mesh_targets
    explicit = mesh_targets.get()
    if explicit is not None:
        return list(explicit)
    return cmds.ls(type="mesh", ni=True, long=True) or []


def get_parent_transform(shape: str) -> str:
    """シェイプから親 Transform フルパスを取得（存在しなければ shape を返す）."""
    return (cmds.listRelatives(shape, p=True, f=True) or [shape])[0]


def ints_after_colon(line: str) -> list[int]:
    """polyInfo 系の1行から、コロン以降の整数トークンを抽出して返す."""
    part = line.split(":", 1)[1] if ":" in line else line
    return [int(tok) for tok in part.strip().split() if tok.lstrip("-").isdigit()]


def component_suffixes(line: str, component_type: str) -> list[str]:
    """polyInfoの1行から指定種類の全コンポーネント接尾辞を取得する."""
    escaped_type = re.escape(component_type)
    return re.findall(rf"\.{escaped_type}\[\d+(?::\d+)?\]", line)


def edge_vertex_indices(mesh: str, edge_index: int) -> tuple[int, int] | None:
    """エッジ端点の頂点インデックス (v0, v1) を取得する."""
    info = cmds.polyInfo(f"{mesh}.e[{edge_index}]", edgeToVertex=True)
    if not info:
        return None
    tokens = [tok for tok in info[0].split() if tok.lstrip("-").isdigit()]
    if len(tokens) >= 2:
        return int(tokens[-2]), int(tokens[-1])
    return None


def vertex_edge_ids(mesh: str, vtx_index: int) -> list[int]:
    """頂点に接続しているエッジ ID の一覧を取得する."""
    info = cmds.polyInfo(f"{mesh}.vtx[{vtx_index}]", vertexToEdge=True)
    if not info:
        return []
    return ints_after_colon(info[0])


def get_face_area(mesh: str, face_index: int) -> float | None:
    """指定メッシュのフェース面積を取得する.

    ``polyInfo`` には面積取得フラグがないため、コンポーネントを指定した
    ``polyEvaluate(faceArea=True)`` を使用する。
    """
    values = cmds.polyEvaluate(
        f"{mesh}.f[{face_index}]",
        faceArea=True,
    )
    if values is None:
        return None
    if isinstance(values, (list, tuple)):
        if not values:
            return None
        values = values[0]
    try:
        return float(values)
    except (TypeError, ValueError):
        return None


def get_vertex_position_cached(
    mesh: str,
    index: int,
    cache: Dict[int, list[float]],
) -> list[float]:
    """頂点座標をキャッシュしながら取得する."""
    if index not in cache:
        cache[index] = cmds.pointPosition(f"{mesh}.vtx[{index}]", world=True)
    return cache[index]


def build_edge_endpoints(mesh: str) -> Dict[int, tuple[int, int]]:
    """メッシュのエッジ毎に端点頂点 (v0, v1) を作成する."""
    edge_count = cmds.polyEvaluate(mesh, edge=True) or 0
    endpoints: Dict[int, tuple[int, int]] = {}
    for edge_index in range(edge_count):
        edge_vertices = edge_vertex_indices(mesh, edge_index)
        if edge_vertices is not None:
            endpoints[edge_index] = edge_vertices
    return endpoints


def is_point_on_open_segment(
    point: list[float],
    start: list[float],
    end: list[float],
    epsilon: float = 1e-6,
) -> bool:
    """点 point が線分 start-end 上（端点を除く）にほぼ乗っているか判定する."""
    abx = end[0] - start[0]
    aby = end[1] - start[1]
    abz = end[2] - start[2]
    apx = point[0] - start[0]
    apy = point[1] - start[1]
    apz = point[2] - start[2]

    ab_len_sq = abx * abx + aby * aby + abz * abz
    if ab_len_sq <= 1e-16:
        return False

    parameter = (apx * abx + apy * aby + apz * abz) / ab_len_sq
    if parameter <= 1e-8 or parameter >= 1 - 1e-8:
        return False

    cross_x = aby * apz - abz * apy
    cross_y = abz * apx - abx * apz
    cross_z = abx * apy - aby * apx
    cross_length = (cross_x * cross_x + cross_y * cross_y + cross_z * cross_z) ** 0.5
    distance = cross_length / (ab_len_sq ** 0.5)
    return distance < epsilon
