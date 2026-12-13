# -*- coding: utf-8 -*-
"""名前関連のバリデーション関数モジュール.

Maya のノード名に関する検証関数を提供します。
命名規則、ネームスペース、重複名などをチェックします。
"""

import maya.cmds as cmds
import re

__all__ = [
    "filter_un_correct_name",
    "filter_namespace_nodes",
    "filter_duplicate_names",
]


def _get_mesh_joint_transform_in_scene() -> list[str]:
    """シーン内部のメッシュ、ジョイント、トランスフォームを取得.

    Returns:
        list[str]: シーン内のTransform/Joint（メッシュは親Transformに変換）のフルパス一覧。
    """
    result: set[str] = set()
    # メッシュは非中間のみを対象にし、親Transformへ変換
    mesh_shapes = cmds.ls(type="mesh", ni=True, long=True) or []
    for shape in mesh_shapes:
        parents = cmds.listRelatives(shape, parent=True, fullPath=True) or []
        if parents:
            result.add(parents[0])
    # ジョイントとトランスフォームを追加
    joints = cmds.ls(type="joint", long=True) or []
    transforms = cmds.ls(type="transform", long=True) or []
    result.update(joints)
    result.update(transforms)
    return sorted(result)


def filter_un_correct_name() -> tuple[str, list[str], list[int]]:
    """Mesh/Joint/Transform の Transform 名を簡易規約でチェックして、違反を返す.

    Returns:
        tuple[str, list[str], list[int]]:
            - kind: "nodes"
            - result_transform_list: 規約に違反している Transform フルパス（検出順、ユニーク）。
            - result_component_list: エラーコード一覧（int値）。

    Notes:
        命名規則:
        0) 文字は小文字英数字とアンダースコアのみ: ``^[a-z0-9_]+$``
        1) 先頭・末尾のアンダースコア禁止
        2) 連続アンダースコア ``__`` 禁止
        3) 少なくとも1つはアンダースコアを含む（単語区切りを想定）
    """
    result_transform_set = set()
    error_code_list: list = []

    # 対象 Transform を収集（mesh は親 Transform に変換）
    targets = _get_mesh_joint_transform_in_scene()
    transform_objs: list[str] = list(targets)

    # 除外対象（標準カメラなど）
    exclude = {"persp", "top", "front", "side"}
    transform_objs = [obj for obj in transform_objs if obj.split("|")[-1] not in exclude]

    # 正規表現の設定
    allowed = re.compile(r"^[A-Za-z0-9_]+$")

    for obj in transform_objs:
        name = obj.split("|")[-1]  # 短名

        # 1) allowedのみ
        if not allowed.match(name):
            result_transform_set.add(obj)
            error_code_list.append(0)  # は許可された文字( A-Z, a-z, 0-9, _ )以外が含まれています。
            continue

        # 2) 先頭・末尾のアンダースコア禁止
        if name.startswith("_") or name.endswith("_"):
            result_transform_set.add(obj)
            error_code_list.append(1)  # 先頭、末尾にアンダースコアがあります。
            continue

        # 3) 連続アンダースコア禁止
        if "__" in name:
            result_transform_set.add(obj)
            error_code_list.append(2)  # 連続アンダースコアがあります。
            continue

        # 4) 少なくとも1つはアンダースコアを含む
        if "_" not in name:
            result_transform_set.add(obj)
            error_code_list.append(3)  # アンダースコアがありません。
            continue

    result_transform_list = sorted(result_transform_set)
    return "nodes", result_transform_list, error_code_list


def filter_namespace_nodes() -> tuple[str, list[str], list[str]]:
    """ネームスペースを含むノードを検出.

    Returns:
        tuple[str, list[str], list[str]]:
            - kind: "nodes"
            - result_transform_list: ネームスペースを含むノードのフルパス一覧（検出順、ユニーク）。
            - result_component_list: 空配列。

    Notes:
        ネームスペース（":"を含む名前）はリファレンスやインポート由来で付与される。
    """
    result_transform_list: list[str] = []
    all_nodes = cmds.ls(long=True) or []

    for node in all_nodes:
        short_name = node.split("|")[-1]
        if ":" in short_name:
            result_transform_list.append(node)

    result_component_list: list[str] = []
    return "nodes", sorted(result_transform_list), result_component_list


def filter_duplicate_names() -> tuple[str, list[str], list[str]]:
    """Mesh と Joint の transform ノードにおける短縮名（最後の階層名）の重複をチェック.

    Returns:
        tuple[str, list[str], list[str]]:
            - kind: "nodes"
            - result_transform_list: 短名が重複しているオブジェクトのフルパス一覧（ユニーク・ソート済み）。
            - result_component_list: 空配列。
    """
    name_dict: dict[str, list[str]] = {}

    targets = _get_mesh_joint_transform_in_scene()
    checked_objs: list[str] = list(targets)

    for full_path in checked_objs:
        short_name = full_path.split("|")[-1]
        if short_name not in name_dict:
            name_dict[short_name] = []
        name_dict[short_name].append(full_path)

    result_transform_list = []
    for name, paths in name_dict.items():
        if len(paths) > 1:
            result_transform_list.extend(paths)

    result_component_list: list[str] = []
    return "nodes", sorted(result_transform_list), result_component_list