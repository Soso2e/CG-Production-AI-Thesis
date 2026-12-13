# -*- coding: utf-8 -*-
"""トポロジー関連のバリデーション関数モジュール.

Maya のメッシュトポロジーに関する検証関数を提供します。
Nゴン、ラミナフェース、非マニフォールド、エッジ、頂点などの問題を検出します。
"""

import maya.cmds as cmds
from typing import Dict

__all__ = [
    "filter_ngons",
    "filter_zero_area_face",
    "filter_lamina_faces",
    "filter_nonmanifold_geometry",
    "filter_nonmanifold_edges",
    "filter_open_edges",
    "filter_zero_length_edges",
    "filter_poles",
    "filter_t_vertices",
    "filter_isolated_vertex",
]


def _get_mesh_in_scene(include_non_intermediate: bool = True) -> list[str]:
    """メッシュのみを取得（ジョイントは含まない）.

    Args:
        include_non_intermediate: 非中間メッシュのみを取得するかどうか。

    Returns:
        list[str]: シーン内にある非中間メッシュシェイプのフルパス名のリスト。
    """
    # メッシュのみを対象に取得
    target_list = cmds.ls(type="mesh", ni=include_non_intermediate, long=True) or []  # 非中間のみ
    return target_list


def _get_parent_transform(shape: str) -> str:
    """シェイプから親Transformフルパスを取得（存在しなければshapeを返す）.

    Args:
        shape: メッシュシェイプのフルパス。

    Returns:
        str: 親Transformのフルパス。取得できない場合は shape をそのまま返す。
    """
    return (cmds.listRelatives(shape, p=True, f=True) or [shape])[0]


def _add_count(counts: Dict[str, int], transform: str, n: int) -> None:
    """transform単位の件数集計に n を加算する.

    Args:
        counts: Transform名をキーとした件数辞書。
        transform: 対象Transform名。
        n: 加算する件数。

    Returns:
        None
    """
    counts[transform] = counts.get(transform, 0) + n


def _messages_from_counts(counts: Dict[str, int], template: str) -> list[str]:
    """transform→件数の辞書から、安定ソートでメッセージ配列を生成.

    Args:
        counts: Transform名をキーとした件数辞書。
        template: メッセージテンプレート（{t} と {count} を含む）。

    Returns:
        list[str]: 生成されたメッセージのリスト。
    """
    return [template.format(t=t, count=counts[t]) for t in sorted(counts.keys())]


def _ints_after_colon(line: str) -> list[int]:
    """polyInfo系の1行から、コロン以降の整数トークンを抽出して返す.

    Args:
        line: polyInfo の出力行。

    Returns:
        list[int]: 抽出された整数のリスト。

    Examples:
        >>> _ints_after_colon("EDGE     3:    14 15")
        [14, 15]
    """
    part = line.split(":", 1)[1] if ":" in line else line
    return [int(tok) for tok in part.strip().split() if tok.lstrip("-").isdigit()]


def _edge_vertex_indices(mesh: str, edge_index: int) -> tuple[int, int] | None:
    """エッジ端点の頂点インデックス (v0, v1) を取得する.

    Args:
        mesh: メッシュシェイプのフルパス。
        edge_index: エッジインデックス。

    Returns:
        tuple[int, int] | None: 端点頂点のタプル。取得できなければ None。

    Notes:
        - `cmds.polyInfo(edgeToVertex=True)` の出力から末尾2つの整数を抽出します。
    """
    info = cmds.polyInfo(f"{mesh}.e[{edge_index}]", edgeToVertex=True)
    if not info:
        return None
    tokens = [tok for tok in info[0].split() if tok.lstrip("-").isdigit()]
    # 形式差異に備えて末尾2つを採用
    if len(tokens) >= 2:
        v0, v1 = int(tokens[-2]), int(tokens[-1])
        return v0, v1
    return None


def _vertex_edge_ids(mesh: str, vtx_index: int) -> list[int]:
    """頂点に接続しているエッジIDの一覧を取得する.

    Args:
        mesh: メッシュシェイプのフルパス。
        vtx_index: 頂点インデックス。

    Returns:
        list[int]: 接続エッジIDのリスト。取得できなければ空配列。

    Notes:
        - `cmds.polyInfo(vertexToEdge=True)` の出力からコロン以降の整数を抽出します。
    """
    info = cmds.polyInfo(f"{mesh}.vtx[{vtx_index}]", vertexToEdge=True)
    if not info:
        return []
    return _ints_after_colon(info[0])


def filter_ngons() -> tuple[str, list[str], list[str]]:
    """Nゴン（頂点数が5以上のフェース）を検出する.

    Returns:
        tuple[str, list[str], list[str]]:
            - kind: "polygon"
            - result_transform_list: 親Transformのフルパス一覧（ユニーク・ソート済み）。
            - result_component_list: 該当フェース（"shape.f[index]"）の一覧（ユニーク・ソート済み）。

    Notes:
        - 各フェースの頂点数を `polyInfo(faceToVertex=True)` で取得して判定します。
    """
    transform_set: set[str] = set()
    face_component_set: set[str] = set()
    meshes = _get_mesh_in_scene()

    for mesh in meshes:
        face_count = cmds.polyEvaluate(mesh, face=True) or 0

        for i in range(face_count):
            info = cmds.polyInfo(f"{mesh}.f[{i}]", faceToVertex=True)
            if not info:
                continue
            line = info[0]
            after_colon = line.split(":", 1)[1]
            vtx_indices = [tok for tok in after_colon.strip().split() if tok.lstrip("-").isdigit()]
            if len(vtx_indices) > 4:
                face_component_set.add(f"{mesh}.f[{i}]")
                transform_set.add(_get_parent_transform(mesh))

    result_transform_list = sorted(transform_set)
    result_component_list = sorted(face_component_set)
    return "polygon", result_transform_list, result_component_list


def filter_lamina_faces() -> tuple[str, list[str], list[str]]:
    """ラミナフェース（二重面）を検出する.

    Returns:
        tuple[str, list[str], list[str]]:
            - kind: "polygon"
            - result_transform_list: 親Transformのフルパス一覧（ユニーク・ソート済み）。
            - result_component_list: 該当フェース（"shape.f[index]"）の一覧（ユニーク・ソート済み）。
    """
    transform_set: set[str] = set()
    face_component_set: set[str] = set()

    for mesh in _get_mesh_in_scene():
        lines = cmds.polyInfo(mesh, laminaFaces=True) or []
        if not lines:
            continue
        for line in lines:
            comp = line.strip().split()[-1]
            if ".f[" not in comp:
                continue
            face_component_set.add(comp)
            shape = comp.split(".f[", 1)[0]
            transform_set.add(_get_parent_transform(shape))

    result_transform_list = sorted(transform_set)
    result_component_list = sorted(face_component_set)
    return "polygon", result_transform_list, result_component_list


def filter_nonmanifold_geometry() -> tuple[str, list[str], list[str]]:
    """非マニフォールドジオメトリ（頂点）を検出する（代表フェースに変換・仮）.

    Returns:
        tuple[str, list[str], list[str]]:
            - kind: "polygon"
            - result_transform_list: 親Transformのフルパス一覧（ユニーク・ソート済み）。
            - result_component_list: 代表フェース（"shape.f[index]"）の一覧（ユニーク・ソート済み）。
    """
    transform_set: set[str] = set()
    face_component_set: set[str] = set()

    for mesh in _get_mesh_in_scene():
        lines = cmds.polyInfo(mesh, nonManifoldVertices=True) or []
        if not lines:
            continue
        for line in lines:
            vtx = line.strip().split()[-1]
            if ".vtx[" not in vtx:
                continue
            face_comps = cmds.polyListComponentConversion(vtx, toFace=True) or []
            if not face_comps:
                continue
            face = face_comps[0]
            face_component_set.add(face)
            shape = face.split(".f[", 1)[0]
            transform_set.add(_get_parent_transform(shape))

    result_transform_list = sorted(transform_set)
    result_component_list = sorted(face_component_set)
    return "polygon", result_transform_list, result_component_list


def _topo_get_face_area(mesh: str, face_index: int) -> float | None:
    """(Topology) 指定メッシュのフェース面積を取得.

    Args:
        mesh: メッシュシェイプのフルパス。
        face_index: フェースインデックス。

    Returns:
        float | None: 面積。取得できない場合は None。
    """
    info = cmds.polyInfo(f"{mesh}.f[{face_index}]", faceArea=True) or []
    if not info:
        return None
    line = info[0]
    # 期待例: "FACE_AREA 0: 0.000000"
    try:
        area_str = line.split(":", 1)[1].strip().split()[0]
        return float(area_str)
    except Exception:
        return None


def _topo_count_zero_area_faces(mesh: str, tolerance: float) -> int:
    """(Topology) ゼロ面積相当のフェース数を数える.

    Args:
        mesh: メッシュシェイプのフルパス。
        tolerance: ゼロと見なす面積の閾値。

    Returns:
        int: ゼロ面積（~0）と判定されたフェース数。
    """
    face_count = cmds.polyEvaluate(mesh, face=True) or 0
    if face_count == 0:
        return 0

    zero_count = 0
    for i in range(face_count):
        area = _topo_get_face_area(mesh, i)
        if area is None:
            continue
        if area <= tolerance:
            zero_count += 1
    return zero_count


def filter_zero_area_face(tolerance: float = 1e-8) -> tuple[str, list[str], list[str]]:
    """ほぼゼロ面積のフェースを検出する.

    Args:
        tolerance: 面積がこの値以下のフェースを「ゼロ面積」とみなす閾値。デフォルトは 1e-8。

    Returns:
        tuple[str, list[str], list[str]]:
            - kind: "polygon"
            - result_transform_list: 親Transformのフルパス一覧（ユニーク・ソート済み）。
            - result_component_list: 該当フェース（"shape.f[index]"）の一覧（ユニーク・ソート済み）。
    """
    transform_set: set[str] = set()
    face_component_set: set[str] = set()

    for mesh in _get_mesh_in_scene():
        face_count = cmds.polyEvaluate(mesh, face=True) or 0
        for i in range(face_count):
            area = _topo_get_face_area(mesh, i)
            if area is None:
                continue
            if area <= tolerance:
                face_component_set.add(f"{mesh}.f[{i}]")
                transform_set.add(_get_parent_transform(mesh))

    result_transform_list = sorted(transform_set)
    result_component_list = sorted(face_component_set)
    return "polygon", result_transform_list, result_component_list


def filter_nonmanifold_edges() -> tuple[str, list[str], list[str]]:
    """非マニフォールドエッジを検出する（代表フェースに変換・仮）.

    Returns:
        tuple[str, list[str], list[str]]:
            - kind: "polygon"
            - result_transform_list: 親Transformのフルパス一覧（ユニーク・ソート済み）。
            - result_component_list: 代表フェース（"shape.f[index]"）の一覧（ユニーク・ソート済み）。
    """
    transform_set: set[str] = set()
    face_component_set: set[str] = set()

    for mesh in _get_mesh_in_scene():
        lines = cmds.polyInfo(mesh, nonManifoldEdges=True) or []
        if not lines:
            continue
        for line in lines:
            edge = line.strip().split()[-1]
            if ".e[" not in edge:
                continue
            face_comps = cmds.polyListComponentConversion(edge, toFace=True) or []
            if not face_comps:
                continue
            face = face_comps[0]
            face_component_set.add(face)
            shape = face.split(".f[", 1)[0]
            transform_set.add(_get_parent_transform(shape))

    result_transform_list = sorted(transform_set)
    result_component_list = sorted(face_component_set)
    return "polygon", result_transform_list, result_component_list


def filter_open_edges() -> tuple[str, list[str], list[str]]:
    """オープンエッジ（接続フェース数が2未満）を検出する.

    Returns:
        tuple[str, list[str], list[str]]:
            - kind: "edge"
            - result_transform_list: 親Transformのフルパス一覧（ユニーク・ソート済み）。
            - result_component_list: 該当エッジ（"shape.e[index]"）の一覧（ユニーク・ソート済み）。
    """
    transform_set: set[str] = set()
    edge_component_set: set[str] = set()

    for mesh in _get_mesh_in_scene():
        edge_count = cmds.polyEvaluate(mesh, edge=True) or 0
        for i in range(edge_count):
            info = cmds.polyInfo(f"{mesh}.e[{i}]", edgeToFace=True)
            if not info:
                edge_component_set.add(f"{mesh}.e[{i}]")
                transform_set.add(_get_parent_transform(mesh))
                continue
            face_ids = _ints_after_colon(info[0])
            if len(face_ids) < 2:
                edge_component_set.add(f"{mesh}.e[{i}]")
                transform_set.add(_get_parent_transform(mesh))

    result_transform_list = sorted(transform_set)
    result_component_list = sorted(edge_component_set)
    return "edge", result_transform_list, result_component_list


def filter_zero_length_edges(tolerance: float = 1e-8) -> tuple[str, list[str], list[str]]:
    """長さがほぼ 0 のエッジを検出する.

    Args:
        tolerance: 長さ 0 とみなすしきい値。デフォルトは 1e-8。

    Returns:
        tuple[str, list[str], list[str]]:
            - kind: "edge"
            - result_transform_list: 親Transformのフルパス一覧（ユニーク・ソート済み）。
            - result_component_list: 該当エッジ（"shape.e[index]"）の一覧（ユニーク・ソート済み）。
    """
    transform_set: set[str] = set()
    edge_component_set: set[str] = set()

    for mesh in _get_mesh_in_scene():
        edge_count = cmds.polyEvaluate(mesh, edge=True) or 0

        for i in range(edge_count):
            endpoints = _edge_vertex_indices(mesh, i)
            if endpoints is None:
                continue
            v0, v1 = endpoints
            p0 = cmds.pointPosition(f"{mesh}.vtx[{v0}]", world=True)
            p1 = cmds.pointPosition(f"{mesh}.vtx[{v1}]", world=True)

            dx = p0[0] - p1[0]
            dy = p0[1] - p1[1]
            dz = p0[2] - p1[2]
            dist_sq = dx * dx + dy * dy + dz * dz

            if dist_sq <= tolerance * tolerance:
                edge_component_set.add(f"{mesh}.e[{i}]")
                transform_set.add(_get_parent_transform(mesh))

    result_transform_list = sorted(transform_set)
    result_component_list = sorted(edge_component_set)
    return "edge", result_transform_list, result_component_list


def filter_poles(threshold: int = 5) -> tuple[str, list[str], list[str]]:
    """高バレンス頂点（接続エッジ数が threshold を超える頂点）を検出する.

    Args:
        threshold: 高バレンスと見なす接続エッジ数（デフォルトは 5 を超える場合）。

    Returns:
        tuple[str, list[str], list[str]]:
            - kind: "vertex"
            - result_transform_list: 親Transformのフルパス一覧（ユニーク・ソート済み）。
            - result_component_list: 該当頂点（"shape.vtx[index]"）の一覧（ユニーク・ソート済み）。
    """
    transform_set: set[str] = set()
    vertex_component_set: set[str] = set()

    for mesh in _get_mesh_in_scene():
        vtx_count = cmds.polyEvaluate(mesh, vertex=True) or 0

        for i in range(vtx_count):
            edge_ids = _vertex_edge_ids(mesh, i)
            if len(edge_ids) > threshold:
                vertex_component_set.add(f"{mesh}.vtx[{i}]")
                transform_set.add(_get_parent_transform(mesh))

    result_transform_list = sorted(transform_set)
    result_component_list = sorted(vertex_component_set)
    return "vertex", result_transform_list, result_component_list


def _get_vertex_position_cached(mesh: str, index: int, cache: Dict[int, list[float]]) -> list[float]:
    """頂点座標をキャッシュしながら取得する.

    Args:
        mesh: メッシュシェイプのフルパス。
        index: 頂点インデックス。
        cache: 取得済み座標キャッシュ。

    Returns:
        list[float]: ワールド座標 [x, y, z]。
    """
    if index not in cache:
        cache[index] = cmds.pointPosition(f"{mesh}.vtx[{index}]", world=True)
    return cache[index]


def _build_edge_endpoints(mesh: str) -> Dict[int, tuple[int, int]]:
    """メッシュのエッジ毎に端点頂点 (v0, v1) を作成する.

    Args:
        mesh: メッシュシェイプのフルパス。

    Returns:
        Dict[int, tuple[int, int]]: edge_index → (v0, v1) のマッピング。
    """
    edge_count = cmds.polyEvaluate(mesh, edge=True) or 0
    endpoints: Dict[int, tuple[int, int]] = {}
    for e in range(edge_count):
        ev = _edge_vertex_indices(mesh, e)
        if ev is None:
            continue
        endpoints[e] = ev
    return endpoints


def _is_point_on_open_segment(p: list[float], a: list[float], b: list[float], epsilon: float = 1e-6) -> bool:
    """点 p が線分 ab 上（端点を除く）にほぼ乗っているかを判定する.

    Args:
        p: 判定する点の座標。
        a: 線分端点 A の座標。
        b: 線分端点 B の座標。
        epsilon: 許容距離。

    Returns:
        bool: 端点を除く線分上に乗っていれば True。

    Notes:
        - t = ((p-a)・(b-a)) / |b-a|^2 を用い、0 < t < 1 かつ 距離 < epsilon で判定。
    """
    ax, ay, az = a[0], a[1], a[2]
    bx, by, bz = b[0], b[1], b[2]
    px, py, pz = p[0], p[1], p[2]

    abx, aby, abz = (bx - ax), (by - ay), (bz - az)
    apx, apy, apz = (px - ax), (py - ay), (pz - az)

    ab_len_sq = abx * abx + aby * aby + abz * abz
    if ab_len_sq <= 1e-16:
        return False

    t = (apx * abx + apy * aby + apz * abz) / ab_len_sq
    if t <= 1e-8 or t >= 1 - 1e-8:
        return False

    # 外積の長さ / |ab|
    cx = aby * apz - abz * apy
    cy = abz * apx - abx * apz
    cz = abx * apy - aby * apx
    cross_len = (cx * cx + cy * cy + cz * cz) ** 0.5
    dist = cross_len / (ab_len_sq ** 0.5)
    return dist < epsilon


def filter_t_vertices() -> tuple[str, list[str], list[str]]:
    """T-Vertex（T字頂点）の疑いがある箇所を検出する（ヒューリスティック）.

    Returns:
        tuple[str, list[str], list[str]]:
            - kind: "vertex"
            - result_transform_list: 親Transformのフルパス一覧（ユニーク・ソート済み）。
            - result_component_list: 疑いのある頂点（"shape.vtx[index]"）の一覧（ユニーク・ソート済み）。

    Notes:
        - Maya 標準に T-Vertex 専用フラグはないため、点と線分の幾何関係に基づく簡易判定を行います。
    """
    transform_set: set[str] = set()
    vertex_component_set: set[str] = set()

    for mesh in _get_mesh_in_scene():
        vtx_count = cmds.polyEvaluate(mesh, vertex=True) or 0
        edge_endpoints = _build_edge_endpoints(mesh)
        vpos_cache: Dict[int, list[float]] = {}

        for v in range(vtx_count):
            pv = _get_vertex_position_cached(mesh, v, vpos_cache)

            is_suspected = False
            for a_idx, b_idx in edge_endpoints.values():
                if v in (a_idx, b_idx):
                    continue
                pos_a = _get_vertex_position_cached(mesh, a_idx, vpos_cache)
                pos_b = _get_vertex_position_cached(mesh, b_idx, vpos_cache)
                if _is_point_on_open_segment(pv, pos_a, pos_b):
                    is_suspected = True
                    break

            if is_suspected:
                vertex_component_set.add(f"{mesh}.vtx[{v}]")
                transform_set.add(_get_parent_transform(mesh))

    result_transform_list = sorted(transform_set)
    result_component_list = sorted(vertex_component_set)
    return "vertex", result_transform_list, result_component_list


def filter_isolated_vertex() -> tuple[str, list[str], list[str]]:
    """孤立頂点（接続エッジ数 0）を検出する.

    Returns:
        tuple[str, list[str], list[str]]:
            - kind: "vertex"
            - result_transform_list: 親Transformのフルパス一覧（ユニーク・ソート済み）。
            - result_component_list: 該当頂点（"shape.vtx[index]"）の一覧（ユニーク・ソート済み）。
    """
    transform_set: set[str] = set()
    vertex_component_set: set[str] = set()

    for mesh in _get_mesh_in_scene():
        vtx_count = cmds.polyEvaluate(mesh, vertex=True) or 0

        for i in range(vtx_count):
            edge_ids = _vertex_edge_ids(mesh, i)
            if len(edge_ids) == 0:
                vertex_component_set.add(f"{mesh}.vtx[{i}]")
                transform_set.add(_get_parent_transform(mesh))

    result_transform_list = sorted(transform_set)
    result_component_list = sorted(vertex_component_set)
    return "vertex", result_transform_list, result_component_list