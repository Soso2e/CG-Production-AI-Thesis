# -*- coding: utf-8 -*-
"""Deterministic progressive QEM simplifier with Semantic LOD penalties.

Pure Python by design so the cost model and collapse history are testable outside Maya.
The Maya adapter is responsible for extracting geometry/attributes and rebuilding meshes.
"""
from __future__ import annotations

import heapq
import math
from copy import deepcopy
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

Vec3 = Tuple[float, float, float]
Face = Tuple[int, int, int]
Edge = Tuple[int, int]
Quadric = Tuple[float, ...]

CHANNELS = (
    "semantic_importance",
    "silhouette_importance",
    "deformation_importance",
    "texture_importance",
    "gameplay_importance",
)

DEFAULT_CHANNEL_WEIGHTS = {
    "semantic_importance": 1.0,
    "silhouette_importance": 1.0,
    "deformation_importance": 1.0,
    "texture_importance": 0.6,
    "gameplay_importance": 1.0,
}

DEFAULT_PENALTIES = {
    "semantic_scale": 12.0,
    "boundary": 80.0,
    "uv": 60.0,
    "normal": 10.0,
    "material": 70.0,
    "hard_edge": 45.0,
    "crease": 50.0,
}


def _edge(a: int, b: int) -> Edge:
    return (a, b) if a < b else (b, a)


def _v_add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _v_sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _v_mul(a: Vec3, value: float) -> Vec3:
    return (a[0] * value, a[1] * value, a[2] * value)


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _length(a: Vec3) -> float:
    return math.sqrt(max(0.0, _dot(a, a)))


def _normalize(a: Vec3) -> Vec3:
    length = _length(a)
    if length <= 1.0e-12:
        return (0.0, 0.0, 0.0)
    return _v_mul(a, 1.0 / length)


def _triangle_normal(points: Sequence[Vec3], face: Face) -> Vec3:
    a, b, c = (points[index] for index in face)
    return _normalize(_cross(_v_sub(b, a), _v_sub(c, a)))


def _quadric_zero() -> Quadric:
    return (0.0,) * 16


def _quadric_add(a: Quadric, b: Quadric) -> Quadric:
    return tuple(a[index] + b[index] for index in range(16))


def _quadric_plane(normal: Vec3, point: Vec3) -> Quadric:
    d = -_dot(normal, point)
    plane = (normal[0], normal[1], normal[2], d)
    return tuple(
        plane[row] * plane[column]
        for row in range(4)
        for column in range(4)
    )


def _quadric_error(quadric: Quadric, point: Vec3) -> float:
    vector = (point[0], point[1], point[2], 1.0)
    total = 0.0
    for row in range(4):
        for column in range(4):
            total += vector[row] * quadric[row * 4 + column] * vector[column]
    return max(0.0, total)


def _det3(matrix: Sequence[Sequence[float]]) -> float:
    return (
        matrix[0][0] * (matrix[1][1] * matrix[2][2] - matrix[1][2] * matrix[2][1])
        - matrix[0][1] * (matrix[1][0] * matrix[2][2] - matrix[1][2] * matrix[2][0])
        + matrix[0][2] * (matrix[1][0] * matrix[2][1] - matrix[1][1] * matrix[2][0])
    )


def _solve3(matrix: Sequence[Sequence[float]], rhs: Sequence[float]) -> Optional[Vec3]:
    determinant = _det3(matrix)
    if abs(determinant) <= 1.0e-12:
        return None
    values = []
    for column in range(3):
        replaced = [list(row) for row in matrix]
        for row in range(3):
            replaced[row][column] = rhs[row]
        values.append(_det3(replaced) / determinant)
    return (values[0], values[1], values[2])


def _optimal_position(quadric: Quadric, a: Vec3, b: Vec3) -> Vec3:
    matrix = (
        (quadric[0], quadric[1], quadric[2]),
        (quadric[4], quadric[5], quadric[6]),
        (quadric[8], quadric[9], quadric[10]),
    )
    solved = _solve3(matrix, (-quadric[3], -quadric[7], -quadric[11]))
    if solved is not None and all(math.isfinite(value) for value in solved):
        return solved
    midpoint = _v_mul(_v_add(a, b), 0.5)
    return min((a, b, midpoint), key=lambda point: _quadric_error(quadric, point))


def _normalize_faces(faces: Iterable[Iterable[int]]) -> List[Face]:
    result = []
    for raw in faces:
        values = tuple(int(item) for item in raw)
        if len(values) == 3 and len(set(values)) == 3:
            result.append(values)
        elif len(values) > 3:
            for index in range(1, len(values) - 1):
                triangle = (values[0], values[index], values[index + 1])
                if len(set(triangle)) == 3:
                    result.append(triangle)
    return result


def _safe_channel_values(
    vertex_count: int,
    values: Optional[Mapping[str, Sequence[float]]],
) -> Dict[str, List[float]]:
    result: Dict[str, List[float]] = {}
    for channel in CHANNELS:
        raw = list((values or {}).get(channel, []))
        result[channel] = [
            max(0.0, min(1.0, float(raw[index] if index < len(raw) else 0.0)))
            for index in range(vertex_count)
        ]
    return result


def _safe_edge_set(values: Optional[Iterable[Iterable[int]]]) -> Set[Edge]:
    result: Set[Edge] = set()
    for raw in values or []:
        pair = tuple(int(item) for item in raw)
        if len(pair) == 2 and pair[0] != pair[1]:
            result.add(_edge(pair[0], pair[1]))
    return result


class ProgressiveQEM(object):
    """Progressive triangle simplifier with deterministic edge-collapse ordering."""

    def __init__(
        self,
        vertices: Sequence[Sequence[float]],
        faces: Iterable[Iterable[int]],
        vertex_channels: Optional[Mapping[str, Sequence[float]]] = None,
        channel_weights: Optional[Mapping[str, float]] = None,
        protected_edges: Optional[Mapping[str, Iterable[Iterable[int]]]] = None,
        penalties: Optional[Mapping[str, float]] = None,
        min_normal_dot: float = 0.0,
        cancel=None,
        average_channel_inheritance: bool = False,
    ) -> None:
        self.cancel = cancel
        self.average_channel_inheritance = average_channel_inheritance
        self.points: List[Vec3] = [
            tuple(float(value) for value in point[:3])
            for point in vertices
        ]
        self.faces: Dict[int, Face] = {
            index: face for index, face in enumerate(_normalize_faces(faces))
        }
        self.active = [True] * len(self.points)
        self.vertex_faces: List[Set[int]] = [set() for _ in self.points]
        self.edge_faces: Dict[Edge, Set[int]] = {}
        self.members: List[Set[int]] = [{index} for index in range(len(self.points))]
        self.channels = _safe_channel_values(len(self.points), vertex_channels)
        self.channel_weights = dict(DEFAULT_CHANNEL_WEIGHTS)
        self.channel_weights.update({
            key: max(0.0, float(value))
            for key, value in (channel_weights or {}).items()
            if key in CHANNELS
        })
        self.penalties = dict(DEFAULT_PENALTIES)
        self.penalties.update({
            key: max(0.0, float(value))
            for key, value in (penalties or {}).items()
        })
        protected_edges = protected_edges or {}
        self.protected_edges = {
            "uv": _safe_edge_set(protected_edges.get("uv")),
            "material": _safe_edge_set(protected_edges.get("material")),
            "hard_edge": _safe_edge_set(protected_edges.get("hard_edge")),
            "crease": _safe_edge_set(protected_edges.get("crease")),
        }
        self.min_normal_dot = max(-1.0, min(1.0, float(min_normal_dot)))
        self.quadrics: List[Quadric] = [_quadric_zero() for _ in self.points]
        self.versions = [0 for _ in self.points]
        self.heap = []
        self.serial = 0
        self.history: List[Dict[str, Any]] = []
        self.initial_face_count = len(self.faces)
        self._validate_input()
        self._build_topology()
        self._build_quadrics()
        self.scale = self._mesh_scale()
        self._seed_heap()

    def _validate_input(self) -> None:
        if len(self.points) < 3 or not self.faces:
            raise ValueError("QEMには3頂点以上の三角形メッシュが必要です。")
        for face in self.faces.values():
            if any(index < 0 or index >= len(self.points) for index in face):
                raise ValueError("Faceに範囲外の頂点Indexがあります。")

    def _build_topology(self) -> None:
        for face_id, face in self.faces.items():
            self._attach_face(face_id, face)

    def _attach_face(self, face_id: int, face: Face) -> None:
        for vertex in face:
            self.vertex_faces[vertex].add(face_id)
        for pair in (
            _edge(face[0], face[1]),
            _edge(face[1], face[2]),
            _edge(face[2], face[0]),
        ):
            self.edge_faces.setdefault(pair, set()).add(face_id)

    def _detach_face(self, face_id: int, face: Face) -> None:
        for vertex in face:
            self.vertex_faces[vertex].discard(face_id)
        for pair in (
            _edge(face[0], face[1]),
            _edge(face[1], face[2]),
            _edge(face[2], face[0]),
        ):
            owners = self.edge_faces.get(pair)
            if owners is None:
                continue
            owners.discard(face_id)
            if not owners:
                self.edge_faces.pop(pair, None)

    def _build_quadrics(self) -> None:
        for face in self.faces.values():
            normal = _triangle_normal(self.points, face)
            if _length(normal) <= 1.0e-12:
                continue
            quadric = _quadric_plane(normal, self.points[face[0]])
            for vertex in face:
                self.quadrics[vertex] = _quadric_add(self.quadrics[vertex], quadric)

    def _mesh_scale(self) -> float:
        lengths = [
            _length(_v_sub(self.points[a], self.points[b]))
            for a, b in self.edge_faces
        ]
        average = sum(lengths) / float(len(lengths)) if lengths else 1.0
        return max(average * average, 1.0e-8)

    def _neighbors(self, vertex: int) -> Set[int]:
        # vertex_faces is updated on every attach/detach/collapse. Reuse this
        # local adjacency instead of scanning every edge for each neighbor query.
        return {neighbor for face_id in self.vertex_faces[vertex]
                for neighbor in self.faces[face_id] if neighbor != vertex}

    def _edge_is_protected(self, a: int, b: int, category: str) -> bool:
        protected = self.protected_edges.get(category, set())
        for left in self.members[a]:
            for right in self.members[b]:
                if _edge(left, right) in protected:
                    return True
        return False

    def _semantic_terms(self, a: int, b: int) -> Dict[str, float]:
        terms = {}
        total = 0.0
        for channel in CHANNELS:
            value = max(self.channels[channel][a], self.channels[channel][b])
            weighted = value * self.channel_weights[channel]
            terms[channel] = weighted
            total += weighted
        terms["semantic"] = total * self.penalties["semantic_scale"] * self.scale
        return terms

    def _normal_term(self, pair: Edge) -> float:
        owners = list(self.edge_faces.get(pair, ()))
        if len(owners) != 2:
            return 0.0
        first = _triangle_normal(self.points, self.faces[owners[0]])
        second = _triangle_normal(self.points, self.faces[owners[1]])
        dot = max(-1.0, min(1.0, _dot(first, second)))
        return (1.0 - dot) * self.penalties["normal"] * self.scale

    def _cost(self, a: int, b: int) -> Tuple[float, Dict[str, float], Vec3]:
        pair = _edge(a, b)
        quadric = _quadric_add(self.quadrics[a], self.quadrics[b])
        position = _optimal_position(quadric, self.points[a], self.points[b])
        semantic = self._semantic_terms(a, b)
        terms = {
            "geometry_error": _quadric_error(quadric, position),
            "semantic_penalty": semantic["semantic"],
            "boundary_penalty": 0.0,
            "uv_penalty": 0.0,
            "normal_penalty": self._normal_term(pair),
            "material_penalty": 0.0,
            "hard_edge_penalty": 0.0,
            "crease_penalty": 0.0,
        }
        if len(self.edge_faces.get(pair, ())) == 1:
            terms["boundary_penalty"] = self.penalties["boundary"] * self.scale
        for category, name in (
            ("uv", "uv_penalty"),
            ("material", "material_penalty"),
            ("hard_edge", "hard_edge_penalty"),
            ("crease", "crease_penalty"),
        ):
            if self._edge_is_protected(a, b, category):
                terms[name] = self.penalties[category] * self.scale
        total = sum(terms.values())
        terms.update({
            "total": total,
            "semantic_importance": semantic["semantic_importance"],
            "silhouette_importance": semantic["silhouette_importance"],
            "deformation_importance": semantic["deformation_importance"],
            "texture_importance": semantic["texture_importance"],
            "gameplay_importance": semantic["gameplay_importance"],
        })
        return total, terms, position

    def _push(self, a: int, b: int) -> None:
        pair = _edge(a, b)
        if pair not in self.edge_faces or not self.active[pair[0]] or not self.active[pair[1]]:
            return
        total, terms, position = self._cost(pair[0], pair[1])
        self.serial += 1
        heapq.heappush(
            self.heap,
            (
                total,
                self.serial,
                pair[0],
                pair[1],
                self.versions[pair[0]],
                self.versions[pair[1]],
                terms,
                position,
            ),
        )

    def _seed_heap(self) -> None:
        for index, (a, b) in enumerate(sorted(self.edge_faces)):
            if index % 128 == 0: self._check_cancel()
            self._push(a, b)

    def _check_cancel(self):
        if self.cancel and self.cancel():
            raise RuntimeError('QEM cancelled')

    def _link_condition(self, a: int, b: int) -> bool:
        owners = self.edge_faces.get(_edge(a, b), set())
        if not owners or len(owners) > 2:
            return False
        common = self._neighbors(a).intersection(self._neighbors(b))
        opposite = set()
        for face_id in owners:
            opposite.update(
                vertex for vertex in self.faces[face_id] if vertex not in (a, b)
            )
        return common == opposite

    def _would_flip(self, a: int, b: int, position: Vec3) -> bool:
        removed_faces = self.edge_faces.get(_edge(a, b), set())
        for face_id in self.vertex_faces[a].union(self.vertex_faces[b]):
            if face_id in removed_faces or face_id not in self.faces:
                continue
            old_face = self.faces[face_id]
            old_normal = _triangle_normal(self.points, old_face)
            new_face = tuple(a if vertex == b else vertex for vertex in old_face)
            if len(set(new_face)) < 3:
                continue
            # Only the three corners are needed; copying the entire mesh for
            # every incident face made flip checks scale with unrelated vertices.
            local_points = [position if vertex == a else self.points[vertex] for vertex in new_face]
            new_normal = _triangle_normal(local_points, (0, 1, 2))
            if (
                _length(new_normal) <= 1.0e-12
                or _dot(old_normal, new_normal) < self.min_normal_dot
            ):
                return True
        return False

    def _pop_valid(self) -> Optional[Tuple[int, int, Dict[str, float], Vec3]]:
        checked = 0
        while self.heap:
            if checked % 128 == 0: self._check_cancel()
            checked += 1
            _, _, a, b, version_a, version_b, terms, _ = heapq.heappop(self.heap)
            pair = _edge(a, b)
            if (
                not self.active[a]
                or not self.active[b]
                or pair not in self.edge_faces
                or version_a != self.versions[a]
                or version_b != self.versions[b]
            ):
                continue
            total, current_terms, position = self._cost(a, b)
            if abs(total - terms["total"]) > 1.0e-9:
                self._push(a, b)
                continue
            if not self._link_condition(a, b) or self._would_flip(a, b, position):
                self.versions[a] += 1
                self.versions[b] += 1
                continue
            return a, b, current_terms, position
        return None

    def _collapse(self, a: int, b: int, terms: Dict[str, float], position: Vec3) -> None:
        keep, remove = (a, b) if a < b else (b, a)
        affected_faces = set(self.vertex_faces[keep]).union(self.vertex_faces[remove])
        affected_vertices = {keep, remove}
        for face_id in affected_faces:
            face = self.faces.get(face_id)
            if face:
                affected_vertices.update(face)
                self._detach_face(face_id, face)

        new_faces = {}
        seen = set()
        for face_id in affected_faces:
            old = self.faces.pop(face_id, None)
            if old is None:
                continue
            replaced = tuple(keep if vertex == remove else vertex for vertex in old)
            if len(set(replaced)) < 3:
                continue
            canonical = tuple(sorted(replaced))
            if canonical in seen:
                continue
            seen.add(canonical)
            new_faces[face_id] = replaced

        old_keep = self.points[keep]
        old_remove = self.points[remove]
        displacement = max(
            _length(_v_sub(position, old_keep)),
            _length(_v_sub(position, old_remove)),
        )
        self.points[keep] = position
        self.quadrics[keep] = _quadric_add(self.quadrics[keep], self.quadrics[remove])
        kept_count, removed_count = len(self.members[keep]), len(self.members[remove])
        for channel in CHANNELS:
            a_value, b_value = self.channels[channel][keep], self.channels[channel][remove]
            if self.average_channel_inheritance:
                value = (a_value * kept_count + b_value * removed_count) / (kept_count + removed_count)
            else:
                value = max(a_value, b_value)
            self.channels[channel][keep] = value
        self.members[keep].update(self.members[remove])
        self.members[remove].clear()
        self.active[remove] = False
        self.versions[keep] += 1
        self.versions[remove] += 1

        for face_id, face in new_faces.items():
            self.faces[face_id] = face
            self._attach_face(face_id, face)
            affected_vertices.update(face)

        local_edges = set()
        for vertex in affected_vertices:
            if 0 <= vertex < len(self.active) and self.active[vertex]:
                self.versions[vertex] += 1
                for neighbor in self._neighbors(vertex):
                    local_edges.add(_edge(vertex, neighbor))
        for pair in sorted(local_edges):
            self._push(pair[0], pair[1])

        self.history.append({
            "step": len(self.history) + 1,
            "kept_vertex": keep,
            "removed_vertex": remove,
            "kept_original_vertices": sorted(self.members[keep]),
            "position": [float(value) for value in position],
            "displacement": float(displacement),
            "face_count": len(self.faces),
            "vertex_count": sum(1 for active in self.active if active),
            "cost": {key: float(value) for key, value in terms.items()},
        })

    def simplify_to_face_count(self, target_face_count: int) -> Dict[str, Any]:
        target = max(4, min(self.initial_face_count, int(target_face_count)))
        while len(self.faces) > target:
            self._check_cancel()
            candidate = self._pop_valid()
            if candidate is None:
                break
            self._collapse(*candidate)
        return self.snapshot()

    def snapshot(self) -> Dict[str, Any]:
        active_vertices = sorted({vertex for face in self.faces.values() for vertex in face})
        remap = {vertex: index for index, vertex in enumerate(active_vertices)}
        vertices = [self.points[vertex] for vertex in active_vertices]
        faces = [
            tuple(remap[vertex] for vertex in face)
            for _, face in sorted(self.faces.items())
        ]
        return {
            "vertices": [[float(value) for value in point] for point in vertices],
            "faces": [list(face) for face in faces],
            "vertex_channels": {
                channel: [self.channels[channel][vertex] for vertex in active_vertices]
                for channel in CHANNELS
            },
            "face_count": len(faces),
            "vertex_count": len(vertices),
            "collapse_count": len(self.history),
            "history": deepcopy(self.history),
            "source_vertex_ids": active_vertices,
        }

    def simplify_progressive(self, target_face_counts: Mapping[int, int]) -> Dict[int, Dict[str, Any]]:
        ordered = sorted(
            (
                (int(level), max(4, int(count)))
                for level, count in target_face_counts.items()
            ),
            key=lambda item: item[1],
            reverse=True,
        )
        snapshots = {}
        for level, count in ordered:
            snapshots[level] = self.simplify_to_face_count(count)
        return snapshots


def simplify_progressive(
    vertices: Sequence[Sequence[float]],
    faces: Iterable[Iterable[int]],
    target_face_counts: Mapping[int, int],
    vertex_channels: Optional[Mapping[str, Sequence[float]]] = None,
    channel_weights: Optional[Mapping[str, float]] = None,
    protected_edges: Optional[Mapping[str, Iterable[Iterable[int]]]] = None,
    penalties: Optional[Mapping[str, float]] = None,
    min_normal_dot: float = 0.0,
    cancel=None,
    average_channel_inheritance: bool = False,
) -> Dict[int, Dict[str, Any]]:
    return ProgressiveQEM(
        vertices=vertices,
        faces=faces,
        vertex_channels=vertex_channels,
        channel_weights=channel_weights,
        protected_edges=protected_edges,
        penalties=penalties,
        min_normal_dot=min_normal_dot,
        cancel=cancel,
        average_channel_inheritance=average_channel_inheritance,
    ).simplify_progressive(target_face_counts)
