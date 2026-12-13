# -*- coding: utf-8 -*-
"""Geometry-only part segmentation for a single mesh (pure Python, no Maya).

Works on one object with one material and no skin. Nothing here assumes a
humanoid, an up axis or world coordinates:

1. Dual face graph (shared edges), connected components, dihedral concavity.
2. Per component: approximate average geodesic distance (AGD) from farthest
   point samples; the AGD minimum is the geodesic centre ("root").
3. Geodesic level sets from the root are cut into bands; each connected piece
   of a band is a Reeb-graph node. Branching of the level sets (where a limb,
   tail, handle or antenna leaves the body) starts a new part.
4. Local diameter per node comes from the ring radius, so no ray casting is
   needed. Elongated parts are split at diameter constrictions (wrist, neck,
   joints of a mechanical arm...).
5. Tiny parts are merged, thick parts next to the root are merged into the
   core, symmetric pairs are found in the PCA frame of the mesh.

The output is a partition: every source face belongs to exactly one part and
face indices are the source polygon ids. The source mesh is never modified.
"""
from __future__ import annotations

import heapq
import math
from collections import defaultdict
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import contract

Vector = Tuple[float, float, float]

DEFAULTS = {
    "band_count": 48,
    "band_face_steps": 2.5,
    "agd_samples": 8,
    "min_part_area_ratio": 0.004,
    "min_part_faces": 12,
    "continuation_diameter_ratio": 0.9,
    "constriction_ratio": 0.80,
    "constriction_min_elongation": 2.5,
    "constriction_min_piece": 0.18,
    "max_constriction_splits": 2,
    "symmetry_tolerance": 0.08,
    "max_parts": 64,
    "crease_weight": 16.0,
    "refine_radius": 0.5,
    "smooth_boundary_concavity": 0.03,
    "patch_attachment_ratio": 1.8,
    "body_branch_share": 0.4,
    "step_ratio": 1.6,
    "shell_area_ratio": 0.015,
}


class Cancelled(RuntimeError):
    pass


# --------------------------------------------------------------------- math
def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _scale(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _length(a):
    return math.sqrt(_dot(a, a))


def _normalize(a):
    size = _length(a)
    return (a[0] / size, a[1] / size, a[2] / size) if size > 1e-20 else (0.0, 0.0, 0.0)


def _median(values: Sequence[float]) -> float:
    data = sorted(values)
    if not data:
        return 0.0
    mid = len(data) // 2
    return data[mid] if len(data) % 2 else 0.5 * (data[mid - 1] + data[mid])


def _jacobi_eigen(matrix: List[List[float]], sweeps: int = 32):
    """Symmetric 3x3 eigen decomposition; returns (values, column vectors) desc."""
    a = [row[:] for row in matrix]
    v = [[1.0 if i == j else 0.0 for j in range(3)] for i in range(3)]
    for _ in range(sweeps):
        off = abs(a[0][1]) + abs(a[0][2]) + abs(a[1][2])
        if off < 1e-18:
            break
        for p, q in ((0, 1), (0, 2), (1, 2)):
            if abs(a[p][q]) < 1e-30:
                continue
            theta = (a[q][q] - a[p][p]) / (2.0 * a[p][q])
            t = (1.0 if theta >= 0 else -1.0) / (abs(theta) + math.sqrt(theta * theta + 1.0))
            c = 1.0 / math.sqrt(t * t + 1.0)
            s = t * c
            for k in range(3):
                akp, akq = a[k][p], a[k][q]
                a[k][p], a[k][q] = c * akp - s * akq, s * akp + c * akq
            for k in range(3):
                apk, aqk = a[p][k], a[q][k]
                a[p][k], a[q][k] = c * apk - s * aqk, s * apk + c * aqk
            for k in range(3):
                vkp, vkq = v[k][p], v[k][q]
                v[k][p], v[k][q] = c * vkp - s * vkq, s * vkp + c * vkq
    pairs = sorted(((a[i][i], (v[0][i], v[1][i], v[2][i])) for i in range(3)), key=lambda item: -item[0])
    return [item[0] for item in pairs], [item[1] for item in pairs]


# ------------------------------------------------------------------ geometry
class MeshGraph(object):
    """Face-level geometry and dual adjacency of a polygon mesh."""

    def __init__(self, vertices: Sequence[Sequence[float]], faces: Sequence[Sequence[int]]):
        self.vertices = [tuple(float(c) for c in v[:3]) for v in vertices]
        self.faces = [list(int(i) for i in face) for face in faces]
        self.face_count = len(self.faces)
        self.centroids: List[Vector] = []
        self.normals: List[Vector] = []
        self.areas: List[float] = []
        self.triangles: List[int] = []
        for face in self.faces:
            points = [self.vertices[i] for i in face]
            center = _scale(
                (sum(p[0] for p in points), sum(p[1] for p in points), sum(p[2] for p in points)),
                1.0 / max(1, len(points)))
            normal = (0.0, 0.0, 0.0)
            for k in range(len(points)):  # Newell normal
                a, b = points[k], points[(k + 1) % len(points)]
                normal = _add(normal, ((a[1] - b[1]) * (a[2] + b[2]), (a[2] - b[2]) * (a[0] + b[0]),
                                       (a[0] - b[0]) * (a[1] + b[1])))
            self.centroids.append(center)
            self.areas.append(0.5 * _length(normal))
            self.normals.append(_normalize(normal))
            self.triangles.append(max(1, len(face) - 2))
        edge_faces: Dict[Tuple[int, int], List[int]] = defaultdict(list)
        for index, face in enumerate(self.faces):
            for k in range(len(face)):
                a, b = face[k], face[(k + 1) % len(face)]
                if a != b:
                    edge_faces[(a, b) if a < b else (b, a)].append(index)
        self.edge_faces = edge_faces
        # neighbours: face -> list of (other, centroid distance, shared edge length, concavity 0..1)
        self.neighbors: List[List[Tuple[int, float, float, float]]] = [[] for _ in range(self.face_count)]
        for (a, b), owners in edge_faces.items():
            if len(owners) < 2:
                continue
            length = _length(_sub(self.vertices[a], self.vertices[b]))
            for i in range(len(owners)):
                for j in range(i + 1, len(owners)):
                    f, g = owners[i], owners[j]
                    if f == g:
                        continue
                    distance = _length(_sub(self.centroids[f], self.centroids[g])) or 1e-12
                    bend = 0.5 * (1.0 - max(-1.0, min(1.0, _dot(self.normals[f], self.normals[g]))))
                    convex = _dot(_sub(self.centroids[g], self.centroids[f]), self.normals[f]) <= 0.0
                    concavity = 0.0 if convex else bend
                    self.neighbors[f].append((g, distance, length, concavity))
                    self.neighbors[g].append((f, distance, length, concavity))
        self._vertex_faces: Optional[List[List[int]]] = None
        self._vertex_edges = None
        self.boundary_edges = sum(1 for owners in edge_faces.values() if len(owners) == 1)
        self.non_manifold_edges = sum(1 for owners in edge_faces.values() if len(owners) > 2)
        self.total_area = sum(self.areas) or 1e-12
        low = [min(v[i] for v in self.vertices) for i in range(3)] if self.vertices else [0, 0, 0]
        high = [max(v[i] for v in self.vertices) for i in range(3)] if self.vertices else [0, 0, 0]
        self.bbox = (tuple(low), tuple(high))
        self.diagonal = _length(_sub(tuple(high), tuple(low))) or 1.0

    def vertex_neighbors(self, face: int) -> List[int]:
        if self._vertex_faces is None:
            table: List[List[int]] = [[] for _ in range(len(self.vertices))]
            for index, members in enumerate(self.faces):
                for vertex in members:
                    table[vertex].append(index)
            self._vertex_faces = table
        output = []
        for vertex in self.faces[face]:
            output.extend(self._vertex_faces[vertex])
        return output

    def components(self) -> List[List[int]]:
        seen = [False] * self.face_count
        output = []
        for start in range(self.face_count):
            if seen[start]:
                continue
            stack, part = [start], []
            seen[start] = True
            while stack:
                face = stack.pop()
                part.append(face)
                for other, _, _, _ in self.neighbors[face]:
                    if not seen[other]:
                        seen[other] = True
                        stack.append(other)
            output.append(sorted(part))
        output.sort(key=lambda faces: -sum(self.areas[f] for f in faces))
        return output

    def dijkstra(self, sources: Iterable[int], allowed: Optional[set] = None,
                 limit: float = math.inf) -> Dict[int, float]:
        distance: Dict[int, float] = {}
        heap = [(0.0, int(s)) for s in sources]
        heapq.heapify(heap)
        while heap:
            value, face = heapq.heappop(heap)
            if face in distance:
                continue
            distance[face] = value
            for other, step, _, _ in self.neighbors[face]:
                if other in distance or (allowed is not None and other not in allowed):
                    continue
                total = value + step
                if total <= limit:
                    heapq.heappush(heap, (total, other))
        return distance

    def pca_frame(self, up_axis: Optional[Vector] = None) -> Dict[str, Any]:
        """メッシュの面積重み付き PCA フレームを計算する.

        Args:
            up_axis: シーンのワールド上方向ベクトル（例: Y-up なら ``(0, 1, 0)``）。
                指定された場合、第1主軸が上方向と正の内積を持つように符号を揃えて
                上下逆さまを防ぐ。

        Returns:
            Dict[str, Any]: ``origin``, ``axes``, ``variance``, ``extent`` を含む辞書。
        """
        weights = self.areas
        total = self.total_area
        mean = _scale(tuple(sum(c[i] * w for c, w in zip(self.centroids, weights)) for i in range(3)), 1.0 / total)
        cov = [[0.0] * 3 for _ in range(3)]
        for c, w in zip(self.centroids, weights):
            d = _sub(c, mean)
            for i in range(3):
                for j in range(3):
                    cov[i][j] += w * d[i] * d[j]
        cov = [[value / total for value in row] for row in cov]
        values, axes = _jacobi_eigen(cov)
        axes = [_normalize(axis) for axis in axes]
        oriented = []
        for idx, axis in enumerate(axes[:2]):
            if idx == 0 and up_axis is not None:
                up_dot = _dot(axis, up_axis)
                if abs(up_dot) > 1e-6:
                    oriented.append(axis if up_dot > 0 else _scale(axis, -1.0))
                    continue
            skew = sum(w * _dot(_sub(c, mean), axis) ** 3 for c, w in zip(self.centroids, weights))
            oriented.append(axis if skew >= 0 else _scale(axis, -1.0))
        oriented.append(_normalize(_cross(oriented[0], oriented[1])))
        projected = [[_dot(_sub(v, mean), axis) for axis in oriented] for v in self.vertices]
        extent = [max(1e-9, max(abs(p[i]) for p in projected)) if projected else 1.0 for i in range(3)]
        return {"origin": mean, "axes": oriented, "variance": values, "extent": extent}


# -------------------------------------------------------------- segmentation
def _check(cancel: Optional[Callable[[], bool]]):
    if cancel and cancel():
        raise Cancelled("Segmentation cancelled")


def _agd(graph: MeshGraph, faces: List[int], samples: int, cancel=None) -> Tuple[Dict[int, float], List[int]]:
    allowed = set(faces)
    seeds = [faces[0]]
    total: Dict[int, float] = defaultdict(float)
    nearest: Dict[int, float] = {face: math.inf for face in faces}
    for _ in range(max(1, samples)):
        _check(cancel)
        distance = graph.dijkstra([seeds[-1]], allowed)
        for face in faces:
            value = distance.get(face, 0.0)
            total[face] += value
            nearest[face] = min(nearest[face], value)
        candidate = max(faces, key=lambda f: (nearest[f], -f))
        if nearest[candidate] <= 0.0 or len(seeds) >= samples:
            break
        seeds.append(candidate)
    count = float(len(seeds))
    return {face: total[face] / count for face in faces}, seeds


def _union_find(items):
    parent = {item: item for item in items}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    return find, union


def _ring_diameter(graph: MeshGraph, faces: Sequence[int]) -> float:
    weights = [graph.areas[f] for f in faces]
    total = sum(weights) or 1e-12
    center = _scale(tuple(sum(graph.centroids[f][i] * w for f, w in zip(faces, weights)) for i in range(3)),
                    1.0 / total)
    ring = 2.0 * sum(_length(_sub(graph.centroids[f], center)) * w for f, w in zip(faces, weights)) / total
    return max(ring, math.sqrt(total))


def _vertex_dijkstra(graph: MeshGraph, sources: Iterable[int], vertices: set) -> Dict[int, float]:
    if graph._vertex_edges is None:
        table: Dict[int, List[Tuple[int, float]]] = defaultdict(list)
        for (a, b) in graph.edge_faces:
            length = _length(_sub(graph.vertices[a], graph.vertices[b]))
            table[a].append((b, length))
            table[b].append((a, length))
        graph._vertex_edges = table
    distance: Dict[int, float] = {}
    heap = [(0.0, int(v)) for v in sources]
    heapq.heapify(heap)
    while heap:
        value, vertex = heapq.heappop(heap)
        if vertex in distance:
            continue
        distance[vertex] = value
        for other, length in graph._vertex_edges.get(vertex, ()):
            if other not in distance and other in vertices:
                heapq.heappush(heap, (value + length, other))
    return distance


def _component_nodes(graph: MeshGraph, faces: List[int], options, cancel=None):
    """Reeb nodes for one connected component.

    Geodesic distance is measured on vertices. A face joins every band its
    vertex-distance range touches, so long triangles keep level-set rings
    connected instead of fragmenting them; for part membership each face is
    owned by the band of its mean vertex distance.
    """
    agd, seeds = _agd(graph, faces, int(options["agd_samples"]), cancel)
    root = min(faces, key=lambda f: (agd[f], f))
    vertex_set = set(v for f in faces for v in graph.faces[f])
    vdist = _vertex_dijkstra(graph, graph.faces[root], vertex_set)
    _check(cancel)
    lo = {f: min(vdist.get(v, 0.0) for v in graph.faces[f]) for f in faces}
    hi = {f: max(vdist.get(v, 0.0) for v in graph.faces[f]) for f in faces}
    distance = {f: sum(vdist.get(v, 0.0) for v in graph.faces[f]) / len(graph.faces[f]) for f in faces}
    reach = max(hi.values()) or 1e-12
    edges = sorted(hi[f] - lo[f] for f in faces)
    typical = edges[len(edges) // 2] if edges else reach
    width = max(reach / max(4, int(options["band_count"])), float(options["band_face_steps"]) * typical)
    bands = max(4, min(int(options["band_count"]), int(reach / width)))

    def band(value):
        return min(bands - 1, int(bands * value / reach))
    band_of = {f: band(distance[f]) for f in faces}
    in_band: Dict[int, List[int]] = defaultdict(list)
    for f in faces:
        for b in range(band(lo[f]), band(hi[f]) + 1):
            in_band[b].append(f)
    nodes: List[Dict[str, Any]] = []
    node_at: Dict[Tuple[int, int], int] = {}
    for b in sorted(in_band):
        members_b = set(in_band[b])
        for face in in_band[b]:
            if (b, face) in node_at:
                continue
            index = len(nodes)
            stack, ring = [face], []
            node_at[(b, face)] = index
            while stack:
                current = stack.pop()
                ring.append(current)
                for other in graph.vertex_neighbors(current):
                    if other in members_b and (b, other) not in node_at:
                        node_at[(b, other)] = index
                        stack.append(other)
            nodes.append({"band": b, "ring": ring, "faces": [f for f in ring if band_of[f] == b]})
    node_of = {f: node_at[(band_of[f], f)] for f in faces}
    parents = defaultdict(set)
    children = defaultdict(set)
    for f in faces:
        span = range(band(lo[f]), band(hi[f]))
        for b in span:
            a, c = node_at[(b, f)], node_at[(b + 1, f)]
            if a != c:
                children[a].add(c)
                parents[c].add(a)
    for index, node in enumerate(nodes):
        node["diameter"] = _ring_diameter(graph, node["ring"])
        node["area"] = sum(graph.areas[f] for f in node["faces"])
        node["parents"] = parents[index]
        node["children"] = children[index]
    return {
        "nodes": nodes, "node_of": node_of, "root": root, "distance": distance, "reach": reach,
        "agd": agd, "agd_seeds": seeds, "band_width": reach / bands, "band_of": band_of,
    }


def _chains(component) -> Dict[int, int]:
    """Group Reeb nodes into chains and remove level-set artefacts.

    Two simplifications run until stable: a chain whose only child has no
    other parent continues into it, and a short split/re-merge "bubble"
    (X -> {B, C, ...} -> Y) is one tube, so X, the bubble and Y are joined.
    Only real branching (a limb leaving the body) survives.
    """
    nodes = component["nodes"]
    find, union = _union_find(range(len(nodes)))
    for index, node in enumerate(nodes):
        if len(node["parents"]) == 1:
            parent = next(iter(node["parents"]))
            if len(nodes[parent]["children"]) == 1:
                union(index, parent)
    for _ in range(64):
        parents = defaultdict(set)
        children = defaultdict(set)
        for index, node in enumerate(nodes):
            a = find(index)
            for child in node["children"]:
                b = find(child)
                if a != b:
                    children[a].add(b)
                    parents[b].add(a)
        changed = False
        for chain in sorted(set(find(i) for i in range(len(nodes)))):
            kids = children.get(chain, set())
            if len(kids) == 1:
                kid = next(iter(kids))
                if parents.get(kid) == {chain}:
                    union(chain, kid)
                    changed = True
                    break
            if len(kids) >= 2 and all(parents.get(k) == {chain} for k in kids):
                grandchildren = [children.get(k, set()) for k in kids]
                if all(len(g) == 1 for g in grandchildren):
                    target = next(iter(grandchildren[0]))
                    if all(g == {target} for g in grandchildren) and parents.get(target) == set(kids):
                        for k in kids:
                            union(chain, k)
                        union(chain, target)
                        changed = True
                        break
        if not changed:
            break
    return {index: find(index) for index in range(len(nodes))}


class _Part(object):
    __slots__ = ("pid", "faces", "nodes", "component", "is_root", "attached_shells")

    def __init__(self, pid, faces, nodes, component, is_root=False):
        self.pid = pid
        self.faces = list(faces)
        self.nodes = list(nodes)
        self.component = component
        self.is_root = is_root
        self.attached_shells = 0


def _part_profile(graph: MeshGraph, component, part: _Part) -> List[Tuple[int, float, float]]:
    """(band, diameter, area) along the geodesic direction, from the part faces."""
    band_of = component["band_of"]
    per_band: Dict[int, List[int]] = defaultdict(list)
    for face in part.faces:
        per_band[band_of.get(face, 0)].append(face)
    return [(band, _ring_diameter(graph, members), sum(graph.areas[f] for f in members))
            for band, members in sorted(per_band.items())]


def _split_constrictions(graph: MeshGraph, component, part: _Part, options) -> List[_Part]:
    profile = _part_profile(graph, component, part)
    if len(profile) < 6:
        return [part]
    diameters = [item[1] for item in profile]
    median = _median(diameters) or 1e-12
    length = len(profile) * component["band_width"]
    if length / median < float(options["constriction_min_elongation"]) * 0.5:
        return [part]
    elongated = length / median >= float(options["constriction_min_elongation"])
    smooth = [sum(diameters[max(0, i - 1):i + 2]) / len(diameters[max(0, i - 1):i + 2])
              for i in range(len(diameters))]
    min_piece = max(2, int(math.ceil(len(profile) * float(options["constriction_min_piece"]))))
    cuts = []
    for i in range(min_piece, len(profile) - min_piece):
        if smooth[i] > smooth[i - 1] or smooth[i] > smooth[i + 1]:
            continue
        before, after = max(smooth[:i]), max(smooth[i + 1:])
        depth = smooth[i] / max(1e-12, min(before, after))
        if elongated and depth <= float(options["constriction_ratio"]):
            cuts.append((depth, i))
    # Step change: a thick body band fused with a thin limb (diameter drops
    # sharply and stays low) is not a constriction but is still two parts.
    best_step = None
    step_piece = max(2, int(math.ceil(0.1 * len(profile))))
    for i in range(step_piece, len(profile) - step_piece + 1):
        before, after = _median(smooth[:i]), _median(smooth[i:])
        step = min(before, after) / max(1e-12, max(before, after))
        if step <= 1.0 / float(options["step_ratio"]) and (best_step is None or step < best_step[0]):
            best_step = (step, i)
    if best_step is not None:
        cuts.append(best_step)
    chosen: List[int] = []
    for depth, index in sorted(cuts):
        spacing = step_piece if best_step is not None and index == best_step[1] else min_piece
        if all(abs(index - other) >= spacing for other in chosen):
            chosen.append(index)
        if len(chosen) >= int(options["max_constriction_splits"]):
            break
    if not chosen:
        return [part]
    boundaries = [profile[i][0] for i in sorted(chosen)]
    nodes = component["nodes"]
    pieces: List[List[int]] = [[] for _ in range(len(boundaries) + 1)]
    for index in part.nodes:
        band = nodes[index]["band"]
        slot = sum(1 for boundary in boundaries if band >= boundary)
        pieces[slot].append(index)
    output = []
    for slot, members in enumerate(pieces):
        if not members:
            continue
        faces = [f for i in members for f in nodes[i]["faces"]]
        if not faces:
            continue
        output.append(_Part(None, faces, members, part.component, part.is_root and slot == 0))
    return output


def _adjacency(graph: MeshGraph, face_part: Mapping[int, Any]):
    shared: Dict[Tuple[Any, Any], float] = defaultdict(float)
    for face, owner in face_part.items():
        for other, _, length, _ in graph.neighbors[face]:
            other_owner = face_part.get(other)
            if other_owner is not None and other_owner != owner:
                key = (owner, other_owner)
                shared[key] += 0.5 * length  # counted from both faces
    return shared


def _boundary_concavity(graph: MeshGraph, face_part: Mapping[int, Any]) -> Dict[Tuple[Any, Any], float]:
    """Length-weighted mean concavity of the shared boundary between two parts."""
    weighted: Dict[Tuple[Any, Any], float] = defaultdict(float)
    lengths: Dict[Tuple[Any, Any], float] = defaultdict(float)
    for face, owner in face_part.items():
        for other, _, length, concavity in graph.neighbors[face]:
            other_owner = face_part.get(other)
            if other_owner is not None and other_owner != owner:
                weighted[(owner, other_owner)] += length * concavity
                lengths[(owner, other_owner)] += length
    return {key: weighted[key] / max(1e-12, lengths[key]) for key in lengths}


def _refine_boundaries(graph: MeshGraph, components, parts: List[_Part], options) -> List[_Part]:
    """Re-grow parts from their interiors so cuts settle on concave creases.

    Interior seeds stay fixed; the faces near the level-set cut are re-assigned
    by a competitive Dijkstra whose edge cost rises steeply across concave
    edges (shoulder, wrist, handle base). Without creases the cut stays near
    its original geodesic position.
    """
    if len(parts) < 2:
        return parts
    weight = float(options["crease_weight"])
    face_part = {f: index for index, part in enumerate(parts) for f in part.faces}
    heap = []
    for index, part in enumerate(parts):
        members = set(part.faces)
        boundary = [f for f in part.faces if any(face_part.get(o) != index for o, _, _, _ in graph.neighbors[f])]
        if not boundary:
            for f in part.faces:
                heap.append((0.0, f, index))
            continue
        inside = graph.dijkstra(boundary, members)
        profile = _part_profile(graph, components[part.component], part)
        radius = float(options["refine_radius"]) * (_median([d for _, d, _ in profile]) or 0.0)
        deepest = max(inside.values()) if inside else 0.0
        threshold = min(radius, 0.6 * deepest)
        seeds = [f for f, value in inside.items() if value >= threshold] or [max(inside, key=inside.get)]
        for f in seeds:
            heap.append((0.0, f, index))
    heapq.heapify(heap)
    owner: Dict[int, int] = {}
    while heap:
        cost, face, index = heapq.heappop(heap)
        if face in owner:
            continue
        owner[face] = index
        for other, step, _, concavity in graph.neighbors[face]:
            if other not in owner:
                heapq.heappush(heap, (cost + step * (1.0 + weight * concavity), other, index))
    for part in parts:
        part.faces = []
    for face in range(graph.face_count):
        parts[owner.get(face, face_part[face])].faces.append(face)
    return [part for part in parts if part.faces]


def _merge_small(graph: MeshGraph, parts: List[_Part], options) -> List[_Part]:
    min_area = float(options["min_part_area_ratio"]) * graph.total_area
    min_faces = int(options["min_part_faces"])
    changed = True
    while changed and len(parts) > 1:
        changed = False
        face_part = {f: index for index, part in enumerate(parts) for f in part.faces}
        shared = _adjacency(graph, face_part)
        order = sorted(range(len(parts)), key=lambda i: sum(graph.areas[f] for f in parts[i].faces))
        for index in order:
            part = parts[index]
            area = sum(graph.areas[f] for f in part.faces)
            if area >= min_area and len(part.faces) >= min_faces:
                continue
            neighbours = [(length, other) for (a, other), length in shared.items() if a == index]
            if not neighbours:
                continue  # an isolated small shell stays its own part
            _, target = max(neighbours)
            parts[target].faces.extend(part.faces)
            parts[target].nodes.extend(part.nodes)
            parts[target].is_root = parts[target].is_root or part.is_root
            del parts[index]
            changed = True
            break
    return parts


def _part_tree(graph: MeshGraph, components, parts: List[_Part], shared):
    """Parent of each part = the neighbour nearer the geodesic centre that
    shares the longest boundary with it (root parts have no parent)."""
    nearest = [min(components[p.component]["distance"].get(f, 0.0) for f in p.faces) for p in parts]
    parent: Dict[int, Optional[int]] = {}
    for index, part in enumerate(parts):
        if part.is_root:
            parent[index] = None
            continue
        closer = [(length, other) for (a, other), length in shared.items()
                  if a == index and parts[other].component == part.component and nearest[other] < nearest[index]]
        parent[index] = max(closer)[1] if closer else None
    children = defaultdict(list)
    for index, owner in parent.items():
        if owner is not None:
            children[owner].append(index)
    return parent, children, nearest


def _merge_core(graph: MeshGraph, components, parts: List[_Part], options, use_creases: bool = False) -> List[_Part]:
    """Fold continuations into their parent along the part tree.

    For every part and its parent (nearer the centre):

    * the parent is the core and the part's subtree holds a large share of the
      component: it is body between branch points (torso band) -> merge;
    * the part hangs on a long boundary relative to its own size: it is a
      surface patch (box bottom, belly, top of a head) -> merge;
    * after crease refinement, a part as thick as its parent (>= 0.9x) meeting
      it along a smooth, non-concave boundary is a continuation -> merge
      (a head on a smooth neck is thinner than the torso and stays);
    * otherwise it stays (limbs, head, tail, antenna, handle loop).
    Only one merge happens per pass; the tree is rebuilt after each.
    """
    continuation = float(options["continuation_diameter_ratio"])
    smooth = float(options["smooth_boundary_concavity"])
    body_share = float(options["body_branch_share"])
    patch_ratio = float(options["patch_attachment_ratio"])
    for _ in range(4 * len(parts) + 4):
        face_part = {f: index for index, part in enumerate(parts) for f in part.faces}
        shared = _adjacency(graph, face_part)
        concavity = _boundary_concavity(graph, face_part)
        parent, children, nearest = _part_tree(graph, components, parts, shared)
        areas = [sum(graph.areas[f] for f in part.faces) for part in parts]
        component_area = defaultdict(float)
        for part, area in zip(parts, areas):
            component_area[part.component] += area

        def subtree_area(index):
            total, stack = 0.0, [index]
            while stack:
                current = stack.pop()
                total += areas[current]
                stack.extend(children.get(current, []))
            return total

        target = None
        for index in sorted(range(len(parts)), key=lambda i: -nearest[i]):
            owner = parent.get(index)
            if owner is None:
                continue
            if parts[owner].is_root and subtree_area(index) / max(1e-12, component_area[parts[index].component]) >= body_share:
                target = (index, owner)
                break
            attachment = shared.get((owner, index), 0.0) / math.sqrt(max(1e-12, areas[index]))
            if attachment >= patch_ratio:
                target = (index, owner)
                break
            if use_creases and concavity.get((owner, index), 1.0) <= smooth:
                profile_parent = _part_profile(graph, components[parts[owner].component], parts[owner])
                profile_child = _part_profile(graph, components[parts[index].component], parts[index])
                if _median([d for _, d, _ in profile_child]) >= continuation * _median([d for _, d, _ in profile_parent]):
                    target = (index, owner)
                    break
        if target is None:
            break
        index, owner = target
        parts[owner].faces.extend(parts[index].faces)
        parts[owner].nodes.extend(parts[index].nodes)
        del parts[index]
    return parts


def _attach_small_shells(graph: MeshGraph, parts: List[_Part], options) -> List[_Part]:
    """Attach small separate shells (scales, teeth, buttons) to the nearest part.

    A shell is a part that is a whole connected component on its own. Shells
    below ``shell_area_ratio`` of the mesh join the spatially nearest part of
    another component (nearest face centroid, coarse grid). The part then is
    not face-connected; that is allowed by the contract.
    """
    threshold = float(options["shell_area_ratio"]) * graph.total_area
    per_component = defaultdict(list)
    for index, part in enumerate(parts):
        per_component[part.component].append(index)
    areas = [sum(graph.areas[f] for f in part.faces) for part in parts]
    shells = [indices[0] for indices in per_component.values() if len(indices) == 1 and areas[indices[0]] < threshold]
    if not shells or len(shells) == len(parts):
        return parts
    shell_set = set(shells)
    cell = graph.diagonal / 64.0
    grid_index: Dict[Tuple[int, int, int], List[Tuple[int, int]]] = defaultdict(list)
    for index, part in enumerate(parts):
        if index in shell_set:
            continue
        for f in part.faces:
            c = graph.centroids[f]
            grid_index[(int(c[0] // cell), int(c[1] // cell), int(c[2] // cell))].append((f, index))

    def nearest(point):
        key = (int(point[0] // cell), int(point[1] // cell), int(point[2] // cell))
        for radius in range(0, 65):
            best = None
            for dx in range(-radius, radius + 1):
                for dy in range(-radius, radius + 1):
                    for dz in range(-radius, radius + 1):
                        if max(abs(dx), abs(dy), abs(dz)) != radius:
                            continue
                        for f, owner in grid_index.get((key[0] + dx, key[1] + dy, key[2] + dz), ()):
                            d = _length(_sub(graph.centroids[f], point))
                            if best is None or d < best[0]:
                                best = (d, owner)
            if best is not None:
                return best[1]
        return None
    attach: Dict[int, int] = {}
    for index in shells:
        part = parts[index]
        weight = areas[index] or 1e-12
        center = _scale(tuple(sum(graph.centroids[f][i] * graph.areas[f] for f in part.faces) for i in range(3)),
                        1.0 / weight)
        owner = nearest(center)
        if owner is not None:
            attach[index] = owner
    for index, owner in attach.items():
        parts[owner].faces.extend(parts[index].faces)
        parts[owner].nodes = list(parts[owner].nodes)
        parts[owner].attached_shells = getattr(parts[owner], "attached_shells", 0) + 1
    return [part for index, part in enumerate(parts) if index not in attach]


def _descriptors(graph: MeshGraph, frame, components, part: _Part, core_diameter: float) -> Dict[str, Any]:
    component = components[part.component]
    profile = _part_profile(graph, component, part)
    diameters = [d for _, d, _ in profile] or [0.0]
    area = sum(graph.areas[f] for f in part.faces) or 1e-12
    center = _scale(tuple(sum(graph.centroids[f][i] * graph.areas[f] for f in part.faces) for i in range(3)),
                    1.0 / area)
    local = _sub(center, frame["origin"])
    position = [round(_dot(local, axis) / extent, 4) for axis, extent in zip(frame["axes"], frame["extent"])]
    distances = [component["distance"].get(f, 0.0) for f in part.faces]
    span = (max(distances) - min(distances)) if distances else 0.0
    diameter = _median(diameters)
    dihedral = []
    for f in part.faces:
        for other, _, _, concavity in graph.neighbors[f]:
            dihedral.append(concavity)
    projected = [[_dot(_sub(graph.vertices[v], frame["origin"]), axis) for axis in frame["axes"]]
                 for f in part.faces for v in graph.faces[f]]
    extent = [round((max(p[i] for p in projected) - min(p[i] for p in projected)) / (2.0 * e), 4)
              for i, e in enumerate(frame["extent"])] if projected else [0.0, 0.0, 0.0]
    return {
        "centroid": [round(c, 6) for c in center],
        "position_pca": position,
        "extent_pca": extent,
        "geodesic_length": round(span, 6),
        "geodesic_length_ratio": round(span / max(1e-12, component["reach"]), 4),
        "distance_from_center_ratio": round(min(distances) / max(1e-12, component["reach"]), 4) if distances else 0.0,
        "diameter_median": round(diameter, 6),
        "diameter_min": round(min(diameters), 6),
        "diameter_max": round(max(diameters), 6),
        "diameter_ratio_to_core": round(diameter / max(1e-12, core_diameter), 4),
        "elongation": round(span / max(1e-12, diameter), 3),
        "concavity_mean": round(sum(dihedral) / max(1, len(dihedral)), 4),
    }


def _symmetry(parts_info: List[Dict[str, Any]], tolerance: float) -> Dict[str, Any]:
    best = {"plane_axis": None, "pairs": []}
    for axis in range(3):
        used, pairs = set(), []
        ordered = sorted(range(len(parts_info)), key=lambda i: -parts_info[i]["area"])
        for i in ordered:
            if i in used:
                continue
            a = parts_info[i]
            pa = a["descriptors"]["position_pca"]
            if abs(pa[axis]) < tolerance:
                continue
            mirror = list(pa)
            mirror[axis] = -mirror[axis]
            candidates = []
            for j in ordered:
                if j == i or j in used:
                    continue
                b = parts_info[j]
                pb = b["descriptors"]["position_pca"]
                area_ratio = min(a["area"], b["area"]) / max(a["area"], b["area"], 1e-12)
                da, db = a["descriptors"]["diameter_median"], b["descriptors"]["diameter_median"]
                diameter_ratio = min(da, db) / max(da, db, 1e-12)
                offset = math.sqrt(sum((m - p) ** 2 for m, p in zip(mirror, pb)))
                ea, eb = a["descriptors"]["elongation"], b["descriptors"]["elongation"]
                elongation_ratio = min(ea, eb) / max(ea, eb, 1e-12)
                if a.get("role") != b.get("role"):
                    continue
                if area_ratio >= 0.7 and diameter_ratio >= 0.7 and elongation_ratio >= 0.7 \
                        and offset <= 2.0 * tolerance:
                    candidates.append((offset, j))
            if candidates:
                _, j = min(candidates)
                used.update((i, j))
                pairs.append((i, j))
        if len(pairs) > len(best["pairs"]):
            best = {"plane_axis": axis, "pairs": pairs}
    return best


def _geometric_constraints(info: Dict[str, Any]) -> Dict[str, Any]:
    descriptors = info["descriptors"]
    triangles = info["triangle_count"]
    constraints = contract.default_constraints()
    elongation = float(descriptors["elongation"])
    if info["role"] in ("protrusion", "segment") and elongation >= 1.5:
        segments = 6
        rings = max(2, min(12, int(round(elongation))))
        floor = 2 * segments * rings + (2 * segments if info["role"] == "protrusion" else 0)
        constraints["min_cross_section_segments"] = segments
        constraints["min_triangles"] = int(min(floor, max(4, 0.6 * triangles)))
        constraints["reasons"].append(
            "thin elongated part: keep >=%d sides x %d rings so it cannot collapse" % (segments, rings))
    elif info["role"] == "isolated_shell":
        constraints["min_triangles"] = int(min(triangles, 12))
        constraints["reasons"].append("separate shell: keep a closed minimum hull")
    else:
        constraints["min_triangles"] = int(min(triangles, 8))
    return constraints


def segment(vertices: Sequence[Sequence[float]], faces: Sequence[Sequence[int]],
            options: Optional[Mapping[str, Any]] = None, cancel: Optional[Callable[[], bool]] = None,
            hints: Optional[Iterable[Mapping[str, Any]]] = None,
            up_axis: Optional[Vector] = None) -> Dict[str, Any]:
    """Segment a polygon mesh into parts. Returns geometry part records.

    ``hints`` are optional existing regions (material, selection set, skin) with
    ``id`` and ``face_indices``; they are reported as overlap metadata only and
    never required.
    """
    config = dict(DEFAULTS)
    config.update(dict(options or {}))
    graph = MeshGraph(vertices, faces)
    if graph.face_count == 0:
        raise ValueError("Mesh has no faces")
    frame = graph.pca_frame(up_axis=up_axis)
    components = []
    parts: List[_Part] = []
    for cid, members in enumerate(graph.components()):
        _check(cancel)
        if len(members) < max(8, int(config["min_part_faces"])):
            components.append({"nodes": [{"band": 0, "faces": members, "diameter": _ring_diameter(graph, members),
                                          "area": sum(graph.areas[f] for f in members), "parents": set(),
                                          "children": set()}],
                               "node_of": {f: 0 for f in members}, "root": members[0],
                               "distance": {f: 0.0 for f in members}, "reach": 1e-12, "band_width": 1e-12,
                               "agd": {f: 0.0 for f in members}, "agd_seeds": [members[0]],
                               "band_of": {f: 0 for f in members}})
            parts.append(_Part(None, members, [0], cid, True))
            continue
        component = _component_nodes(graph, members, config, cancel)
        components.append(component)
        chain_of = _chains(component)
        grouped: Dict[int, List[int]] = defaultdict(list)
        for node, chain in chain_of.items():
            grouped[chain].append(node)
        root_node = component["node_of"][component["root"]]
        for chain, node_ids in sorted(grouped.items()):
            faces_in = [f for n in node_ids for f in component["nodes"][n]["faces"]]
            if not faces_in:
                continue  # chain made only of band-spanning faces owned elsewhere
            parts.append(_Part(None, faces_in, node_ids, cid, chain_of[root_node] == chain))
    _check(cancel)
    parts = _merge_small(graph, parts, config)
    # Split chains at constrictions before folding torso bands into the core,
    # so a neck/wrist inside an internal chain still separates head/hand.
    split: List[_Part] = []
    for part in parts:
        split.extend(_split_constrictions(graph, components[part.component], part, config) if not part.is_root else [part])
    parts = _merge_small(graph, split, config)
    parts = _merge_core(graph, components, parts, config)
    parts = _refine_boundaries(graph, components, parts, config)
    parts = _merge_core(graph, components, parts, config, use_creases=True)
    parts = _merge_small(graph, parts, config)
    parts = _attach_small_shells(graph, parts, config)
    if len(parts) > int(config["max_parts"]):
        config["min_part_area_ratio"] = float(config["min_part_area_ratio"]) * 3.0
        parts = _merge_small(graph, parts, config)

    # Deterministic ids: order by component, distance from the centre, then face id.
    def order_key(part):
        component = components[part.component]
        return (part.component, 0 if part.is_root else 1,
                min(component["distance"].get(f, 0.0) for f in part.faces), min(part.faces))
    parts.sort(key=order_key)
    face_part = {}
    for index, part in enumerate(parts):
        part.pid = "part:%02d" % index
        part.faces.sort()
        for f in part.faces:
            face_part[f] = part.pid
    shared = _adjacency(graph, face_part)
    neighbours = defaultdict(dict)
    for (a, b), length in shared.items():
        neighbours[a][b] = round(length, 6)

    core_diameter = {}
    for part in parts:
        if part.is_root:
            core_diameter[part.component] = _median([d for _, d, _ in _part_profile(graph, components[part.component], part)])
    info: List[Dict[str, Any]] = []
    for part in parts:
        descriptors = _descriptors(graph, frame, components, part, core_diameter.get(part.component, 1e-12))
        info.append({
            "region_id": part.pid,
            "part": part,
            "area": sum(graph.areas[f] for f in part.faces),
            "descriptors": descriptors,
            "triangle_count": sum(graph.triangles[f] for f in part.faces),
        })

    # Hierarchy: the neighbour closest to the component centre is the parent.
    by_id = {item["region_id"]: item for item in info}
    for item in info:
        part = item["part"]
        component = components[part.component]
        own = min(component["distance"].get(f, 0.0) for f in part.faces)
        candidates = [(min(components[by_id[n]["part"].component]["distance"].get(f, 0.0)
                           for f in by_id[n]["part"].faces), n) for n in neighbours[item["region_id"]]]
        closer = [c for c in candidates if c[0] < own - 1e-12]
        item["parent_id"] = min(closer)[1] if closer and not part.is_root else None
    parts_per_component = defaultdict(int)
    for part in parts:
        parts_per_component[part.component] += 1
    for item in info:
        item["children_ids"] = sorted(other["region_id"] for other in info if other["parent_id"] == item["region_id"])
        if item["part"].is_root:
            secondary_shell = item["part"].component > 0 and parts_per_component[item["part"].component] == 1
            item["role"] = "isolated_shell" if secondary_shell else "core"
        elif not item["children_ids"]:
            item["role"] = "protrusion"
        else:
            item["role"] = "segment"
    for item in info:
        depth, cursor = 0, item
        while cursor["parent_id"] and depth < 64:
            cursor = by_id[cursor["parent_id"]]
            depth += 1
        item["depth"] = depth

    symmetry = _symmetry(info, float(config["symmetry_tolerance"]))
    pair_of = {}
    for i, j in symmetry["pairs"]:
        pair_of[info[i]["region_id"]] = info[j]["region_id"]
        pair_of[info[j]["region_id"]] = info[i]["region_id"]

    hint_regions = [dict(h) for h in (hints or []) if h.get("face_indices")]
    regions = []
    for item in info:
        part = item["part"]
        faces_set = set(part.faces)
        overlaps = {}
        for hint in hint_regions:
            hint_faces = set(int(f) for f in hint["face_indices"])
            if hint.get("metadata", {}).get("whole_object") or len(hint_faces) == graph.face_count:
                continue
            common = len(faces_set & hint_faces)
            if common:
                overlaps[str(hint["id"])] = round(common / float(len(faces_set)), 4)
        side = "none"
        if item["region_id"] in pair_of and symmetry["plane_axis"] is not None:
            coordinate = item["descriptors"]["position_pca"][symmetry["plane_axis"]]
            side = "positive" if coordinate > 0 else "negative"
        elif symmetry["plane_axis"] is not None and abs(
                item["descriptors"]["position_pca"][symmetry["plane_axis"]]) < float(config["symmetry_tolerance"]):
            side = "on_plane"
        region = {
            "region_id": item["region_id"],
            "kind": "geometry_part",
            "partition": True,
            "role": item["role"],
            "face_indices": list(part.faces),
            "face_count": len(part.faces),
            "triangle_count": item["triangle_count"],
            "area": round(item["area"], 8),
            "area_ratio": round(item["area"] / graph.total_area, 6),
            "component_id": part.component,
            "parent_id": item["parent_id"],
            "children_ids": item["children_ids"],
            "depth": item["depth"],
            "adjacent": dict(sorted(neighbours[item["region_id"]].items())),
            "symmetry_pair_id": pair_of.get(item["region_id"]),
            "symmetry_side": side,
            "descriptors": item["descriptors"],
            "attached_shell_count": int(part.attached_shells),
            "metadata_overlap": dict(sorted(overlaps.items(), key=lambda kv: -kv[1])[:6]),
        }
        region["constraints"] = _geometric_constraints(dict(item, role=item["role"]))
        region["semantic"] = contract.default_semantic(
            "preserve_silhouette" if item["role"] == "protrusion" else "balanced")
        regions.append(region)
    face_region = [face_part[f] for f in range(graph.face_count)]
    return {
        "method": "geodesic_level_set_reeb_v1",
        "options": {k: config[k] for k in sorted(DEFAULTS)},
        "face_count": graph.face_count,
        "triangle_count": sum(graph.triangles),
        "component_count": len(components),
        "boundary_edges": graph.boundary_edges,
        "non_manifold_edges": graph.non_manifold_edges,
        "pca_frame": {"origin": list(frame["origin"]), "axes": [list(a) for a in frame["axes"]],
                      "extent": list(frame["extent"]), "variance": list(frame["variance"])},
        "symmetry": {"plane_axis_pca": symmetry["plane_axis"], "pair_count": len(symmetry["pairs"])},
        "regions": regions,
        "face_region": face_region,
    }
