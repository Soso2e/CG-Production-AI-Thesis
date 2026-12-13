# -*- coding: utf-8 -*-
"""祖先にメッシュを持つ Transform（不正な親子関係）を検出する."""

import maya.cmds as cmds
from validator_library.Common import build_result, create_detail_list

name = "親ジオメトリ"
tooltip = "Transform に不正な親子関係が無いか確認"


def _has_mesh_in_ancestors(node: str) -> bool:
    """指定 Transform の祖先に非中間 mesh Shape が存在するか."""
    parents = cmds.listRelatives(node, parent=True, fullPath=True) or []
    while parents:
        parent = parents[0]
        if cmds.listRelatives(parent, shapes=True, noIntermediate=True, type="mesh"):
            return True
        parents = cmds.listRelatives(parent, parent=True, fullPath=True) or []
    return False


def execute():
    """メッシュTransform配下へ親子付けされたTransformを検出する."""
    result_set: set[str] = set()
    for transform in cmds.ls(type="transform", long=True) or []:
        # 自身がメッシュを持つ場合も除外しない。メッシュTransformの下に
        # 別のメッシュTransformがあるケースも不正な親子関係として検出する。
        if _has_mesh_in_ancestors(transform):
            result_set.add(transform)

    target_list = sorted(result_set)
    detail_list = create_detail_list(
        target_list,
        "はメッシュShapeを持つTransformの配下にあります。",
    )
    return build_result(target_list, detail_list)
