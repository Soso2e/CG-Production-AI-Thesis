# -*- coding: utf-8 -*-
"""複数の UV セットを持つメッシュを検出する."""

import maya.cmds as cmds
from validator_library.uv._helpers import get_mesh_shapes, get_parent_transform
from validator_library.Common import build_result, create_detail_list

name = "複数UVセット"
tooltip = "不要なUVセットの複数所持が無いか確認"


def execute():
    """複数 UV セットチェックを実行する.

    Returns:
        ValidationResult: チェック結果。
    """
    result_list: list[str] = []
    seen: set[str] = set()

    for shape in get_mesh_shapes():
        uv_sets = cmds.polyUVSet(shape, q=True, allUVSets=True) or []
        if len(uv_sets) > 1:
            parent = get_parent_transform(shape)
            if parent and parent not in seen:
                seen.add(parent)
                result_list.append(parent)

    detail_list = create_detail_list(result_list, "は不要な複数のUVセットを持っています。")
    return build_result(result_list, detail_list)
