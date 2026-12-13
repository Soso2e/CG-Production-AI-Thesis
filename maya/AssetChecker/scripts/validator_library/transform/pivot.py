# -*- coding: utf-8 -*-
"""原点にピボットがないアセット Root / ルートジョイントを検出する."""

import maya.cmds as cmds
from validator_library.transform._helpers import (
    collect_asset_roots, get_joints, pivot_nearly_zero
)
from validator_library.Common import build_result, create_detail_list

name = "ピボット中心"
tooltip = "ピボットが中心にあるか確認"

_TOLERANCE = 1e-4


def execute():
    """ピボット中心チェックを実行する.

    Returns:
        ValidationResult: チェック結果。
    """
    result_set: set[str] = set()

    # メッシュ側: アセット Root のピボット確認
    for root in collect_asset_roots():
        rp = cmds.xform(root, q=True, ws=True, rp=True)
        sp = cmds.xform(root, q=True, ws=True, sp=True)
        if not (pivot_nearly_zero(rp, _TOLERANCE) and pivot_nearly_zero(sp, _TOLERANCE)):
            result_set.add(root)

    # ジョイント側: ルートジョイントのワールド位置確認
    for joint in get_joints():
        parents = cmds.listRelatives(joint, parent=True, fullPath=True)
        if parents and cmds.nodeType(parents[0]) == "joint":
            continue  # ルートでないジョイントはスキップ
        pos = cmds.xform(joint, q=True, ws=True, t=True)
        if not pivot_nearly_zero(pos, _TOLERANCE):
            result_set.add(joint)

    target_list = sorted(result_set)
    detail_list = create_detail_list(target_list, "のピボットが原点（中心）にありません。")
    return build_result(target_list, detail_list)
