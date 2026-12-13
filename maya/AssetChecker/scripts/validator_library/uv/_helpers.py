# -*- coding: utf-8 -*-
"""uv カテゴリ内の共有ヘルパー関数.

このファイルは _ で始まるためローダーのスキャン対象外です。
"""

from __future__ import annotations

import maya.api.OpenMaya as om
import maya.cmds as cmds


def get_mesh_shapes() -> list[str]:
    """非中間メッシュシェイプのフルパス一覧を返す."""
    return cmds.ls(type="mesh", ni=True, long=True) or []


def get_parent_transform(shape: str) -> str:
    """シェイプの親 Transform フルパスを返す（見つからなければ空文字）."""
    parents = cmds.listRelatives(shape, p=True, f=True) or []
    return parents[0] if parents else ""


def get_uv_count(shape: str) -> int:
    """現在のUVセットに含まれるUVの総数を返す."""
    return int(cmds.polyEvaluate(shape, uv=True) or 0)


def get_current_uv_set(shape: str) -> str:
    """現在のUVセット名を返す。存在しなければ空文字を返す."""
    current = cmds.polyUVSet(shape, query=True, currentUVSet=True) or []
    if isinstance(current, (list, tuple)):
        return str(current[0]) if current else ""
    return str(current) if current else ""


def _get_mesh_dag_path(shape: str):
    selection = om.MSelectionList()
    selection.add(shape)
    return selection.getDagPath(0)


def iter_face_uv_points(shape: str):
    """各フェースのUV座標をローカル頂点順で返す.

    UVが一部でも未割り当てのフェースは空配列を返す。Maya API 2.0の
    ``MItMeshPolygon.getUVs`` を使うため、コンポーネント文字列の並び順に
    依存せず反転判定できる。
    """
    uv_set = get_current_uv_set(shape)
    face_count = int(cmds.polyEvaluate(shape, face=True) or 0)
    if not uv_set:
        for face_index in range(face_count):
            yield face_index, []
        return

    iterator = om.MItMeshPolygon(_get_mesh_dag_path(shape))
    while not iterator.isDone():
        face_index = iterator.index()
        if iterator.hasUVs(uv_set):
            u_values, v_values = iterator.getUVs(uv_set)
            vertex_count = iterator.polygonVertexCount()
            if len(u_values) == vertex_count and len(v_values) == vertex_count:
                points = [
                    (float(u_value), float(v_value))
                    for u_value, v_value in zip(u_values, v_values)
                ]
            else:
                points = []
        else:
            points = []
        yield face_index, points
        iterator.next()


def get_all_uv_coords(shape: str) -> list[tuple[float, float]]:
    """シェイプの全 UV 座標をインデックス順で返す.

    Args:
        shape: メッシュシェイプのフルパス。

    Returns:
        list[tuple[float, float]]: (u, v) 座標タプルのリスト。
    """
    uv_set = get_current_uv_set(shape)
    if not uv_set:
        return []
    fn_mesh = om.MFnMesh(_get_mesh_dag_path(shape))
    if fn_mesh.numUVs(uv_set) <= 0:
        return []
    u_values, v_values = fn_mesh.getUVs(uv_set)
    return [(float(u_val), float(v_val)) for u_val, v_val in zip(u_values, v_values)]


def get_uv_shell_aabbs(shape: str) -> list[tuple[float, float, float, float]]:
    """現在の UV セットにおける各 UV シェルの AABB を 1 パスで計算して返す.

    Args:
        shape: メッシュシェイプのフルパス。

    Returns:
        list[tuple[float, float, float, float]]:
            各シェルの ``(min_u, max_u, min_v, max_v)`` リスト。
            UV が存在しない、またはシェルが 1 つ以下の場合は空または要素 1 件のリスト。
    """
    uv_set = get_current_uv_set(shape)
    if not uv_set:
        return []
    fn_mesh = om.MFnMesh(_get_mesh_dag_path(shape))
    if fn_mesh.numUVs(uv_set) <= 0:
        return []

    shell_count, shell_ids = fn_mesh.getUvShellsIds(uv_set)
    if shell_count <= 0:
        return []

    u_values, v_values = fn_mesh.getUVs(uv_set)
    min_u_list = [float("inf")] * shell_count
    max_u_list = [float("-inf")] * shell_count
    min_v_list = [float("inf")] * shell_count
    max_v_list = [float("-inf")] * shell_count

    for uv_index, shell_id in enumerate(shell_ids):
        if shell_id < 0 or shell_id >= shell_count:
            continue
        u_val = float(u_values[uv_index])
        v_val = float(v_values[uv_index])
        if u_val < min_u_list[shell_id]:
            min_u_list[shell_id] = u_val
        if u_val > max_u_list[shell_id]:
            max_u_list[shell_id] = u_val
        if v_val < min_v_list[shell_id]:
            min_v_list[shell_id] = v_val
        if v_val > max_v_list[shell_id]:
            max_v_list[shell_id] = v_val

    return [
        (min_u_list[idx], max_u_list[idx], min_v_list[idx], max_v_list[idx])
        for idx in range(shell_count)
        if min_u_list[idx] != float("inf")
    ]


def has_overlapping_uv_aabbs(
    shell_aabbs: list[tuple[float, float, float, float]],
    min_overlap_area: float = 1e-6,
    eps: float = 1e-6,
) -> bool:
    """UV シェルの AABB 群に重なりがあるかを Sweep-and-Prune で判定する.

    Args:
        shell_aabbs: 各シェルの ``(min_u, max_u, min_v, max_v)`` リスト。
        min_overlap_area: 重なりとみなす最小面積。
        eps: 軸上の重なり許容誤差。

    Returns:
        bool: 重なり候補が 1 組以上あれば True。
    """
    if len(shell_aabbs) <= 1:
        return False

    sorted_aabbs = sorted(shell_aabbs, key=lambda box: box[0])
    box_count = len(sorted_aabbs)
    for first_index in range(box_count):
        first = sorted_aabbs[first_index]
        first_max_u = first[1]
        for second_index in range(first_index + 1, box_count):
            second = sorted_aabbs[second_index]
            if second[0] >= first_max_u - eps:
                break
            is_overlap, area = aabb_overlap(first, second, eps=eps)
            if is_overlap and area >= min_overlap_area:
                return True
    return False


def iter_face_uv_indices(shape: str):
    """各フェースに対応する UV インデックス配列を返す（シェル抽出用）."""
    face_count = int(cmds.polyEvaluate(shape, face=True) or 0)
    for face_index in range(face_count):
        uv_components = cmds.polyListComponentConversion(
            f"{shape}.f[{face_index}]",
            toUV=True,
        ) or []
        uv_elements = cmds.filterExpand(uv_components, sm=35, expand=True) or []
        uv_ids: list[int] = []
        for element in uv_elements:
            left = element.rfind("[")
            right = element.rfind("]")
            if left == -1 or right == -1 or right <= left + 1:
                continue
            try:
                uv_ids.append(int(element[left + 1:right]))
            except ValueError:
                continue
        if uv_ids:
            yield face_index, uv_ids


def polygon_signed_area(points: list[tuple[float, float]]) -> float:
    """2D 座標列の符号付き面積を返す."""
    if len(points) < 3:
        return 0.0
    area = 0.0
    for index, (x1, y1) in enumerate(points):
        x2, y2 = points[(index + 1) % len(points)]
        area += x1 * y2 - x2 * y1
    return area * 0.5


class _DSU:
    """簡易 Union-Find（UV シェル抽出用）."""

    def __init__(self, size: int) -> None:
        self.parent = list(range(size))
        self.rank = [0] * size

    def find(self, value: int) -> int:
        while self.parent[value] != value:
            self.parent[value] = self.parent[self.parent[value]]
            value = self.parent[value]
        return value

    def union(self, first: int, second: int) -> None:
        root_first, root_second = self.find(first), self.find(second)
        if root_first == root_second:
            return
        if self.rank[root_first] < self.rank[root_second]:
            self.parent[root_first] = root_second
        elif self.rank[root_first] > self.rank[root_second]:
            self.parent[root_second] = root_first
        else:
            self.parent[root_second] = root_first
            self.rank[root_first] += 1


def build_uv_shells(shape: str) -> list[set[int]]:
    """UV インデックス共有に基づきフェースを UV シェルに分割する."""
    face_count = int(cmds.polyEvaluate(shape, face=True) or 0)
    if face_count == 0:
        return []
    disjoint_set = _DSU(face_count)
    uv_to_faces: dict[int, list[int]] = {}
    for face_index, uv_ids in iter_face_uv_indices(shape):
        for uv_id in uv_ids:
            uv_to_faces.setdefault(uv_id, []).append(face_index)
    for faces in uv_to_faces.values():
        first = faces[0]
        for other in faces[1:]:
            disjoint_set.union(first, other)
    roots: dict[int, set[int]] = {}
    for face_index in range(face_count):
        roots.setdefault(disjoint_set.find(face_index), set()).add(face_index)
    return list(roots.values())


def aabb_from_faces(
    shape: str,
    uv_coords: list[tuple[float, float]],
    face_ids: set[int],
) -> tuple[float, float, float, float]:
    """シェルに含まれる UV の AABB を返す."""
    min_u = min_v = float("inf")
    max_u = max_v = float("-inf")
    for face_index, uv_ids in iter_face_uv_indices(shape):
        if face_index not in face_ids:
            continue
        for uv_id in uv_ids:
            if 0 <= uv_id < len(uv_coords):
                u_value, v_value = uv_coords[uv_id]
                min_u = min(min_u, u_value)
                max_u = max(max_u, u_value)
                min_v = min(min_v, v_value)
                max_v = max(max_v, v_value)
    if min_u == float("inf"):
        return (0.0, 0.0, 0.0, 0.0)
    return (min_u, max_u, min_v, max_v)


def aabb_overlap(
    first: tuple[float, float, float, float],
    second: tuple[float, float, float, float],
    eps: float = 1e-6,
) -> tuple[bool, float]:
    """2つの AABB が重なるかと重なり面積を返す."""
    overlap_u = min(first[1], second[1]) - max(first[0], second[0])
    overlap_v = min(first[3], second[3]) - max(first[2], second[2])
    if overlap_u <= eps or overlap_v <= eps:
        return (False, 0.0)
    return (True, overlap_u * overlap_v)
