# -*- coding: utf-8 -*-
"""UV関連のバリデーション関数モジュール.

Maya のUVに関する検証関数を提供します。
UV範囲、未割り当て、複数セット、重なり、反転などをチェックします。
"""

import maya.cmds as cmds

__all__ = [
    "filter_uv_out_of_01",
    "filter_uv_unassigned",
    "filter_uv_multiple_sets",
    "filter_uv_overlapping",
    "filter_uv_flipped",
]


def _get_mesh_shapes_in_scene() -> list[str]:
    """メッシュシェイプ（フルパス, 非中間のみ）を取得する.

    Returns:
        list[str]: シーン内の非中間メッシュシェイプのフルパスリスト。
    """
    mesh_list = cmds.ls(type="mesh", ni=True, long=True) or []
    return mesh_list


def _get_parent_transform(shape: str) -> str:
    """シェイプの親トランスフォーム（フルパス）を1つ返す.

    Args:
        shape: メッシュシェイプのフルパス。

    Returns:
        str: 親トランスフォームのフルパス（見つからなければ空文字）。
    """
    parents = cmds.listRelatives(shape, p=True, f=True) or []
    return parents[0] if parents else ""


def _get_uv_sets(shape: str) -> list[str]:
    """メッシュで利用可能なUVセット名一覧を返す.

    Args:
        shape: メッシュシェイプのフルパス。

    Returns:
        list[str]: UVセット名のリスト。
    """
    uv_sets = cmds.polyUVSet(shape, q=True, allUVSets=True) or []
    return list(uv_sets)


def _get_active_uv_set(shape: str) -> str:
    """アクティブUVセット名を返す（なければ空文字）.

    Args:
        shape: メッシュシェイプのフルパス。

    Returns:
        str: アクティブUVセット名。
    """
    name = cmds.polyUVSet(shape, q=True, currentUVSet=True) or []
    # currentUVSet は単一名を返すが、環境によってはリストで返ることがあるため対応
    if isinstance(name, (list, tuple)):
        return name[0] if name else ""
    return name or ""


def _get_uv_count(shape: str) -> int:
    """UVの総数を返す。存在しない場合は0.

    Args:
        shape: メッシュシェイプのフルパス。

    Returns:
        int: UV数。
    """
    return int(cmds.polyEvaluate(shape, uv=True) or 0)


def _get_all_uv_coords(shape: str) -> list[tuple[float, float]]:
    """シェイプの全UV座標をインデックス順で返す.

    Args:
        shape: メッシュシェイプのフルパス。

    Returns:
        list[tuple[float, float]]: [(u, v), ...] のリスト（map[0..n-1]の順）。
    """
    uv_count = _get_uv_count(shape)
    if uv_count <= 0:
        return []
    uv_comp_range = f"{shape}.map[0:{uv_count - 1}]"
    u_list = cmds.polyEditUV(uv_comp_range, q=True, u=True) or []
    v_list = cmds.polyEditUV(uv_comp_range, q=True, v=True) or []
    return list(zip(u_list, v_list))


def _iter_face_uv_indices(shape: str):
    """各フェースに対応するUVインデックス配列を順に返すジェネレータ.

    Args:
        shape: メッシュシェイプのフルパス。

    Yields:
        tuple[int, list[int]]: (フェースID, UVインデックスリスト) のタプル。

    Notes:
        polyInfo -faceToUV に依存せず、polyListComponentConversion(toUV=True) と
        filterExpand(sm=35) を用いて、当該フェースに割り当てられたUVを取得する。
        取得される順序はフェース頂点順（Maya依存）で返る想定。
    """
    face_count = int(cmds.polyEvaluate(shape, face=True) or 0)
    for i in range(face_count):
        face_comp = f"{shape}.f[{i}]"
        uv_comp = cmds.polyListComponentConversion(face_comp, toUV=True) or []
        uv_elements = cmds.filterExpand(uv_comp, sm=35, expand=True) or []  # 35: polygon UVs
        if not uv_elements:
            continue
        uv_ids: list[int] = []
        for uv_elem in uv_elements:
            # 例: "|pCube1|pCubeShape1.map[123]" → 123 を抽出
            lb_index = uv_elem.rfind("[")
            rb_index = uv_elem.rfind("]")
            if lb_index == -1 or rb_index == -1 or rb_index <= lb_index + 1:
                continue
            try:
                uv_ids.append(int(uv_elem[lb_index+1:rb_index]))
            except ValueError:
                continue
        if uv_ids:
            yield i, uv_ids


def _polygon_signed_area(points: list[tuple[float, float]]) -> float:
    """2D座標列の、符号付き面積を返す.

    Args:
        points: [(u, v), ...] 頂点列（閉路でなくてよい）。

    Returns:
        float: 面積（符号付き）。
    """
    if len(points) < 3:
        return 0.0
    area = 0.0
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    return area * 0.5


def _round_uv(u: float, v: float, ndigits: int = 4) -> tuple[float, float]:
    """UV座標を四捨五入して、タプルで返す（重複検知のため）.

    Args:
        u: U座標。
        v: V座標。
        ndigits: 丸め桁数。

    Returns:
        tuple[float, float]: 丸めたUV座標。
    """
    return (round(float(u), ndigits), round(float(v), ndigits))


# --- Overlap (Shell/Face) Helpers -------------------------------------------

class _DSU:
    """簡易Union-Find（UVシェル抽出用）."""

    def __init__(self, n: int) -> None:
        """初期化.

        Args:
            n: 要素数。

        Returns:
            None
        """
        self.parent = list(range(n))
        self.rank = [0]*n

    def find(self, x: int) -> int:
        """要素の属するグループの代表を返す.

        Args:
            x: 要素インデックス。

        Returns:
            int: 代表要素のインデックス。
        """
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        """2つの要素を同じグループに統合する.

        Args:
            a: 要素インデックス。
            b: 要素インデックス。

        Returns:
            None
        """
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        if self.rank[ra] < self.rank[rb]:
            self.parent[ra] = rb
        elif self.rank[ra] > self.rank[rb]:
            self.parent[rb] = ra
        else:
            self.parent[rb] = ra
            self.rank[ra] += 1


def _build_uv_shells(shape: str) -> list[set[int]]:
    """UVインデックス共有に基づきフェースを連結成分＝UVシェルに分割する.

    Args:
        shape: メッシュシェイプのフルパス。

    Returns:
        list[set[int]]: 各要素は、同一シェルに属するフェースIDの集合。
    """
    face_count = int(cmds.polyEvaluate(shape, face=True) or 0)
    if face_count == 0:
        return []
    dsu = _DSU(face_count)
    uv_to_faces: dict[int, list[int]] = {}
    for f_id, uv_ids in _iter_face_uv_indices(shape):
        for uid in uv_ids:
            uv_to_faces.setdefault(uid, []).append(f_id)
    # 同一UVを共有するフェースをUnion
    for faces in uv_to_faces.values():
        base = faces[0]
        for other in faces[1:]:
            dsu.union(base, other)
    roots: dict[int, set[int]] = {}
    for i in range(face_count):
        r = dsu.find(i)
        roots.setdefault(r, set()).add(i)
    return list(roots.values())


def _aabb_from_faces(shape: str, uv_coords: list[tuple[float, float]], face_ids: set[int]) -> tuple[float, float, float, float]:
    """シェル（または任意のフェース集合）に含まれるUVのAABBを返す.

    Args:
        shape: メッシュシェイプのフルパス。
        uv_coords: UV座標リスト。
        face_ids: 対象フェースIDの集合。

    Returns:
        tuple[float, float, float, float]: (min_u, max_u, min_v, max_v)。
    """
    min_u = min_v = float("inf")
    max_u = max_v = float("-inf")
    for f_id, uv_ids in _iter_face_uv_indices(shape):
        if f_id not in face_ids:
            continue
        for uid in uv_ids:
            if 0 <= uid < len(uv_coords):
                u, v = uv_coords[uid]
                if u < min_u: min_u = u
                if u > max_u: max_u = u
                if v < min_v: min_v = v
                if v > max_v: max_v = v
    if min_u == float("inf"):
        return (0.0, 0.0, 0.0, 0.0)
    return (min_u, max_u, min_v, max_v)


def _aabb_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float], eps: float = 1e-6) -> tuple[bool, float]:
    """2つのAABBが重なるかと、重なり領域の概算面積を返す.

    Args:
        a: AABB (min_u, max_u, min_v, max_v)。
        b: AABB (min_u, max_u, min_v, max_v)。
        eps: 許容誤差。

    Returns:
        tuple[bool, float]: (重なりの有無, 重なり面積)。
    """
    a_min_u, a_max_u, a_min_v, a_max_v = a
    b_min_u, b_max_u, b_min_v, b_max_v = b
    overlap_u = min(a_max_u, b_max_u) - max(a_min_u, b_min_u)
    overlap_v = min(a_max_v, b_max_v) - max(a_min_v, b_min_v)
    if overlap_u <= eps or overlap_v <= eps:
        return (False, 0.0)
    return (True, overlap_u * overlap_v)


def filter_uv_out_of_01() -> tuple[str, list[str], list[str]]:
    """UVが [0,1] 範囲外にあるコンポーネントを検出する.

    Returns:
        tuple[str, list[str], list[str]]:
            - 種別: "uv"
            - result_transform_list: 0-1範囲外のUVを含む親Transformのフルパス一覧（検出順、ユニーク）。
            - result_component_list: 範囲外UVのコンポーネント一覧（"shape.map[index]"、検出順、ユニーク）。

    Notes:
        - UV座標取得は `polyEditUV` を使用。非中間(ni=True)のシェイプのみを対象。
    """
    # 検出順を保持するため、set/ソートは使わず、seenで重複除去のみ行う
    shapes = _get_mesh_shapes_in_scene()

    result_transform_list: list[str] = []
    result_component_list: list[str] = []
    seen_tf: set[str] = set()
    seen_comp: set[str] = set()

    eps: float = 1e-5

    for shape in shapes:
        uv_count = cmds.polyEvaluate(shape, uv=True) or 0
        if uv_count == 0:
            continue
        uv_comp_range = f"{shape}.map[0:{uv_count - 1}]"
        u_list = cmds.polyEditUV(uv_comp_range, q=True, u=True) or []
        v_list = cmds.polyEditUV(uv_comp_range, q=True, v=True) or []

        def is_oob(u: float, v: float) -> bool:
            return (u < 0.0 - eps) or (u > 1.0 + eps) or (v < 0.0 - eps) or (v > 1.0 + eps)

        for idx, (u, v) in enumerate(zip(u_list, v_list)):
            if is_oob(u, v):
                comp = f"{shape}.map[{idx}]"
                if comp not in seen_comp:
                    seen_comp.add(comp)
                    result_component_list.append(comp)
                parent = _get_parent_transform(shape)
                if parent and parent not in seen_tf:
                    seen_tf.add(parent)
                    result_transform_list.append(parent)

    return "uv", result_transform_list, result_component_list


def filter_uv_unassigned() -> tuple[str, list[str], list[str]]:
    """UVが未割り当て（UVが存在しない）オブジェクトを検出する.

    Returns:
        tuple[str, list[str], list[str]]:
            - 種別: "uv"
            - result_transform_list: UVが存在しない親Transformのフルパス一覧（検出順、ユニーク）。
            - result_component_list: 該当コンポーネントはないため空配列。
    """
    # 検出順を保持
    shapes = _get_mesh_shapes_in_scene()

    result_transform_list: list[str] = []
    seen_tf: set[str] = set()

    for shape in shapes:
        if _get_uv_count(shape) == 0:
            parent = _get_parent_transform(shape)
            if parent and parent not in seen_tf:
                seen_tf.add(parent)
                result_transform_list.append(parent)

    result_component_list: list[str] = []
    return "uv", result_transform_list, result_component_list


def filter_uv_multiple_sets() -> tuple[str, list[str], list[str]]:
    """複数のUVセットを持つオブジェクトを検出する.

    Returns:
        tuple[str, list[str], list[str]]:
            - 種別: "uv"
            - result_transform_list: 複数のUVセットを持つ親Transformのフルパス一覧（検出順、ユニーク）。
            - result_component_list: 該当UVコンポーネントは特定しないため空配列。
    """
    # 検出順を保持
    shapes = _get_mesh_shapes_in_scene()

    result_transform_list: list[str] = []
    seen_tf: set[str] = set()

    for shape in shapes:
        uv_sets = _get_uv_sets(shape)
        if len(uv_sets) > 1:
            parent = _get_parent_transform(shape)
            if parent and parent not in seen_tf:
                seen_tf.add(parent)
                result_transform_list.append(parent)

    result_component_list: list[str] = []
    return "uv", result_transform_list, result_component_list


def filter_uv_overlapping() -> tuple[str, list[str], list[str]]:
    """UVシェル同士の"重なり"をAABBで近似検出する（シェルベース）.

    Returns:
        tuple[str, list[str], list[str]]:
            - 種別: "polygon"
            - result_transform_list: UVシェルの重なりが検出された親Transformのフルパス一覧（検出順、ユニーク）。
            - result_component_list: 重なりが検出されたシェルに属するフェース（"shape.f[index]"、検出順、ユニーク）。

    Notes:
        - UV座標の点一致ではなく、シェルのAABB交差で近似検出。
        - 最小重なり面積やしきい値は関数内定数で調整可能。
    """
    MIN_OVERLAP_AREA = 1e-6
    EPS = 1e-6

    shapes = _get_mesh_shapes_in_scene()

    result_transform_list: list[str] = []
    result_component_list: list[str] = []
    seen_tf: set[str] = set()
    seen_face: set[str] = set()

    for shape in shapes:
        uv_coords = _get_all_uv_coords(shape)
        if not uv_coords:
            continue
        shells = _build_uv_shells(shape)
        if len(shells) <= 1:
            continue

        shell_aabbs = [_aabb_from_faces(shape, uv_coords, face_ids) for face_ids in shells]
        overlapped_shell_indices: set[int] = set()

        for i in range(len(shell_aabbs)):
            for j in range(i + 1, len(shell_aabbs)):
                is_overlap, area = _aabb_overlap(shell_aabbs[i], shell_aabbs[j], EPS)
                if is_overlap and area >= MIN_OVERLAP_AREA:
                    overlapped_shell_indices.add(i)
                    overlapped_shell_indices.add(j)

        if overlapped_shell_indices:
            parent = _get_parent_transform(shape)
            if parent and parent not in seen_tf:
                seen_tf.add(parent)
                result_transform_list.append(parent)
            for idx in overlapped_shell_indices:
                for f_id in shells[idx]:
                    comp = f"{shape}.f[{f_id}]"
                    if comp not in seen_face:
                        seen_face.add(comp)
                        result_component_list.append(comp)

    return "polygon", result_transform_list, result_component_list


def filter_uv_flipped(epsilon: float = 1e-10) -> tuple[str, list[str], list[str]]:
    """反転UV（面のUVが裏返っている）を検出する.

    Args:
        epsilon: 面積の数値誤差しきい値。

    Returns:
        tuple[str, list[str], list[str]]:
            - 種別: "polygon"
            - result_transform_list: 反転UVが検出された親Transformのフルパス一覧（検出順、ユニーク）。
            - result_component_list: 反転と判定されたフェースのコンポーネント一覧（"shape.f[index]"、検出順、ユニーク）。
    """
    shapes = _get_mesh_shapes_in_scene()

    result_transform_list: list[str] = []
    result_component_list: list[str] = []
    seen_tf: set[str] = set()
    seen_face: set[str] = set()

    for shape in shapes:
        uv_coords = _get_all_uv_coords(shape)
        if not uv_coords:
            continue

        for f_id, uv_ids in _iter_face_uv_indices(shape):
            uv_points = [uv_coords[uid] for uid in uv_ids if 0 <= uid < len(uv_coords)]
            if _polygon_signed_area(uv_points) < -epsilon:
                comp = f"{shape}.f[{f_id}]"
                if comp not in seen_face:
                    seen_face.add(comp)
                    result_component_list.append(comp)
                parent = _get_parent_transform(shape)
                if parent and parent not in seen_tf:
                    seen_tf.add(parent)
                    result_transform_list.append(parent)

    return "polygon", result_transform_list, result_component_list