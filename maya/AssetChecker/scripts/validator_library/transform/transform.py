# -*- coding: utf-8 -*-
"""トランスフォーム関連のバリデーション関数モジュール.

Maya のトランスフォームノードに関する検証関数を提供します。
フリーズ、ピボット、階層構造などをチェックします。
"""

import maya.cmds as cmds

__all__ = [
    "filter_unfreeze",
    "filter_uncenter_pivots",
    "filter_parent_geometry",
    "filter_empty_groups"
]


# === Mesh / Joint utilities ===
def _get_mesh_in_scene() -> list[str]:
    """シーン内の Mesh の親トランスフォームノード（フルパス）を取得する.

    Returns:
        list[str]: 非中間メッシュシェイプの親トランスフォームのフルパスのリスト。
    """
    mesh_list = []
    meshes = cmds.ls(type="mesh", ni=True, long=True) or []
    for shape in meshes:
        parent = cmds.listRelatives(shape, p=True, f=True) or []
        if parent:
            mesh_list.append(parent[0])
    return mesh_list


def _get_joint_in_scene() -> list[str]:
    """シーン内のジョイントノードのフルパス一覧を取得する.

    Returns:
        list[str]: ジョイントノードのフルパスのリスト。
    """
    joint_list = cmds.ls(type="joint", long=True) or []
    return joint_list


def _is_frozen(current_object: str) -> bool:
    """トランスフォームがフリーズされているかを確認する.

    Translate/Rotate/Scale/Shear がそれぞれ (0,0,0), (0,0,0), (1,1,1), (0,0,0) であることを確認する。

    Args:
        current_object: 対象オブジェクトのフルパス。

    Returns:
        bool: すべての属性がデフォルト値の場合は True、そうでなければ False。
    """
    t = cmds.getAttr(current_object + ".translate")[0]  # type: tuple[float, float, float]
    r = cmds.getAttr(current_object + ".rotate")[0]
    s = cmds.getAttr(current_object + ".scale")[0]
    sh = cmds.getAttr(current_object + ".shear")[0]
    return (t == (0.0, 0.0, 0.0) and
            r == (0.0, 0.0, 0.0) and
            s == (1.0, 1.0, 1.0) and
            sh == (0.0, 0.0, 0.0))


# === Freeze checks ===
def filter_unfreeze(ignore_joints: bool = True) -> tuple[str, list[str], list[str]]:
    """フリーズされていないオブジェクト（TRS/Shear がデフォルト値でないもの）を抽出する.

    `ignore_joints` 引数は現在未使用（将来のための予約）。
    メッシュは親トランスフォームでチェックし、ジョイントは直接チェックする。

    Args:
        ignore_joints: ジョイントを無視するかどうか。デフォルトは True（未使用）。

    Returns:
        tuple[str, list[str], list[str]]:
            - kind: "nodes"
            - result_transform_list: 検出されたTransform（またはノード）のフルパス一覧（検出順、ユニーク）。
            - result_component_list: 該当コンポーネント（今回は空配列）。
    """
    targets = _get_mesh_in_scene() + ([] if ignore_joints else _get_joint_in_scene())
    result_transform_list: set[str] = set()
    for target in targets:
        if not _is_frozen(target):
            result_transform_list.add(target)

    result_component_list: list[str] = []
    return "nodes", sorted(result_transform_list), result_component_list


# --- up : freeze --- --- below : pivot ---


def _pivot_nearly_zero(values: list[float] | tuple[float, ...], tolerance: float) -> bool:
    """(Pivot) 絶対値が tolerance 以下かを判定する補助関数.

    Args:
        values: 判定対象の数値リストまたはタプル。
        tolerance: 許容誤差。これ以下の値を 0 とみなす。

    Returns:
        bool: すべての値が許容誤差内であれば True。
    """
    return all(abs(v) <= tolerance for v in values)


def _pivot_collect_asset_roots() -> list[str]:
    """(Pivot) メッシュ子孫を持つ最上位Transform(アセットRoot)を列挙する.

    Returns:
        list[str]: アセットRootのフルパスの昇順リスト。
    """
    asset_roots: set[str] = set()
    mesh_parent_transforms = _get_mesh_in_scene()  # 親Transformのリストを再利用
    for transform_node in mesh_parent_transforms:
        top_transform = transform_node
        parent_nodes = cmds.listRelatives(top_transform, parent=True, fullPath=True) or []
        while parent_nodes:
            parent_transform = parent_nodes[0]
            # 親の配下に mesh があるか
            if cmds.listRelatives(parent_transform, ad=True, type="mesh"):
                top_transform = parent_transform
                parent_nodes = cmds.listRelatives(top_transform, parent=True, fullPath=True) or []
            else:
                break
        asset_roots.add(top_transform)
    return sorted(asset_roots)


def _pivot_at_origin(node: str, tolerance: float) -> bool:
    """(Pivot) Transform の rp/sp が原点にあるか判定する.

    Args:
        node: 判定対象のTransformノードのフルパス。
        tolerance: 許容誤差。原点(0,0,0)からこの距離以内なら原点とみなす。

    Returns:
        bool: rpおよびspが許容誤差内で原点にあれば True。
    """
    rotate_pivot = cmds.xform(node, q=True, ws=True, rp=True)
    scale_pivot = cmds.xform(node, q=True, ws=True, sp=True)
    return _pivot_nearly_zero(rotate_pivot, tolerance) and _pivot_nearly_zero(scale_pivot, tolerance)


def _pivot_collect_root_joints() -> list[str]:
    """(Pivot) 親がjointでない最上位ジョイントを列挙する.

    Returns:
        list[str]: 最上位ジョイントのフルパスの昇順リスト。
    """
    joints = _get_joint_in_scene()
    root_joints: list[str] = []
    for joint in joints:
        parent_node = cmds.listRelatives(joint, parent=True, fullPath=True)
        if not (parent_node and cmds.nodeType(parent_node[0]) == "joint"):
            root_joints.append(joint)
    return sorted(root_joints)


def _pivot_round_tuple(
        values: list[float] | tuple[float, ...],
        precision: int = 4
) -> tuple[float, ...]:
    """(Pivot) 表示用に丸めたタプルを生成する.

    Args:
        values: 丸め対象の数値リストまたはタプル。
        precision: 小数点以下の丸め桁数。

    Returns:
        tuple[float, ...]: 丸め後の値を持つタプル。
    """
    return tuple(round(v, precision) for v in values)


# === Pivot / Origin checks ===
def filter_uncenter_pivots(ignore_joints: bool = False, ignore_mesh_groups: bool = False, tolerance: float = 1e-4) -> tuple[str, list[str], list[str]]:
    """原点(0,0,0)にピボットがないノードを抽出する.

    Args:
        ignore_joints: ジョイント系のチェックを無視する場合 True。デフォルト False。
        ignore_mesh_groups: メッシュ親グループ(アセットRoot)のチェックを無視する場合 True。デフォルト False。
        tolerance: 許容誤差(絶対値)。

    Returns:
        tuple[str, list[str], list[str]]:
            - kind: "nodes"
            - result_transform_list: 検出されたTransform（またはノード）のフルパス一覧（検出順、ユニーク）。
            - result_component_list: 該当コンポーネント（今回は空配列）。
    """
    result_transform_list: set[str] = set()

    # --- メッシュ側: アセットRootのピボット
    if not ignore_mesh_groups:
        for root in _pivot_collect_asset_roots():
            if not _pivot_at_origin(root, tolerance):
                result_transform_list.add(root)

    # --- ジョイント側: 最上位ジョイントのワールド位置
    if not ignore_joints:
        for root_joint in _pivot_collect_root_joints():
            position = cmds.xform(root_joint, q=True, ws=True, t=True)
            if not _pivot_nearly_zero(position, tolerance):
                result_transform_list.add(root_joint)

    result_component_list: list[str] = []
    return "nodes", sorted(result_transform_list), result_component_list


# === Transform hierarchy sanity checks ===
def _has_mesh_in_ancestors(node: str) -> bool:
    """指定Transformの祖先に mesh シェイプを持つノードが存在するか.

    Args:
        node: 判定対象のTransformフルパス。

    Returns:
        bool: 祖先のどこかに非中間 mesh シェイプがあれば True。
    """
    parent_nodes = cmds.listRelatives(node, parent=True, fullPath=True) or []
    while parent_nodes:
        parent_path = parent_nodes[0]
        if cmds.listRelatives(parent_path, s=True, ni=True, type="mesh"):
            return True
        parent_nodes = cmds.listRelatives(parent_path, parent=True, fullPath=True) or []
    return False


def filter_parent_geometry() -> tuple[str, list[str], list[str]]:
    """祖先に mesh を持つ Transform を抽出（= メッシュの下にさらにメッシュ/Transformがある"悪い階層"）.

    Returns:
        tuple[str, list[str], list[str]]:
            - kind: "nodes"
            - result_transform_list: 検出されたTransform（またはノード）のフルパス一覧（検出順、ユニーク）。
            - result_component_list: 該当コンポーネント（今回は空配列）。
    """
    transform_paths: list[str] = cmds.ls(type="transform", long=True) or []
    # 自身が mesh を持つ Transform は"親メッシュ"側なのでスキップし、配下の Transform を問題視する
    result_transform_list: set[str] = set()
    for transform_path in transform_paths:
        # 自身がメッシュ直親ならスキップ（子側で拾う）
        if cmds.listRelatives(transform_path, s=True, ni=True, type="mesh"):
            continue
        if _has_mesh_in_ancestors(transform_path):
            result_transform_list.add(transform_path)
    result_component_list: list[str] = []
    return "nodes", sorted(result_transform_list), result_component_list


def filter_empty_groups() -> tuple[str, list[str], list[str]]:
    """子もシェイプも持たない空の Transform を抽出.

    Returns:
        tuple[str, list[str], list[str]]:
            - kind: "nodes"
            - result_transform_list: 検出されたTransform（またはノード）のフルパス一覧（検出順、ユニーク）。
            - result_component_list: 該当コンポーネント（今回は空配列）。

    Notes:
        最小実装：単純に「子が居ない」Transformを空とみなす。
        運用に応じて「子は居るが全てダミーTransformのみ」等の拡張も可能。
    """
    transform_paths: list[str] = cmds.ls(type="transform", long=True) or []
    result_transform_list: list[str] = []
    for transform_path in transform_paths:
        # 形状は Transform 自身の子シェイプなので、総合的に子が居なければ空
        child_paths = cmds.listRelatives(transform_path, c=True, f=True) or []
        if not child_paths:
            result_transform_list.append(transform_path)
    result_component_list: list[str] = []
    return "nodes", sorted(set(result_transform_list)), result_component_list