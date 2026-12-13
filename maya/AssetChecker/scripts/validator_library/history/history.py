# -*- coding: utf-8 -*-
"""非デフォーマ系の不要なコンストラクションヒストリを持つメッシュを検出する."""

from typing import List, Set

import maya.cmds as cmds

from validator_library.Common import build_result, create_detail_list

name = "ヒストリ"
tooltip = "不要なヒストリが残っていないか確認"

_DEFORMERS = {
    "skinCluster",
    "blendShape",
    "cluster",
    "lattice",
    "ffd",
    "wire",
    "nonLinear",
    "deltaMush",
    "sculpt",
}
_FORBIDDEN_EXACT_TYPES = {"deleteComponent"}


def _get_final_mesh_shapes() -> List[str]:
    """中間シェイプを除いた最終 mesh shape のフルパスを返す."""
    shapes = cmds.ls(type="mesh", dag=True, shapes=True, long=True) or []
    return [shape for shape in shapes if not cmds.getAttr(shape + ".intermediateObject")]


def execute():
    """ポリゴン編集系の不要なヒストリを検出する."""
    result_set: Set[str] = set()

    for shape in _get_final_mesh_shapes():
        history = cmds.listHistory(shape, pruneDagObjects=True) or []
        flagged = False
        for history_node in history:
            node_type = cmds.nodeType(history_node)
            if not node_type or node_type in _DEFORMERS:
                continue
            # tweakはデフォーマチェーンに正常に含まれることがあるため、
            # 単独では不要ヒストリと判定しない。
            if node_type.startswith("poly") or node_type in _FORBIDDEN_EXACT_TYPES:
                flagged = True
                break
        if not flagged:
            continue
        for parent in cmds.listRelatives(shape, parent=True, fullPath=True) or []:
            result_set.add(parent)

    target_list = sorted(result_set)
    detail_list = create_detail_list(target_list, "には不要なヒストリが含まれています。")
    return build_result(target_list, detail_list)
