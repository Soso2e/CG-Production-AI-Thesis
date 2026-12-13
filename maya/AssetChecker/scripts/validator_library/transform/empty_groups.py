# -*- coding: utf-8 -*-
"""子もシェイプも持たない空の Transform グループを検出する."""

import maya.cmds as cmds
from validator_library.Common import build_result, create_detail_list

name = "空グループ"
tooltip = "子の無い空グループが無いか確認"


def execute():
    """空グループチェックを実行する.

    Returns:
        ValidationResult: チェック結果。
    """
    target_list = sorted(set(
        t for t in (cmds.ls(type="transform", long=True) or [])
        if not (cmds.listRelatives(t, c=True, f=True) or [])
    ))
    detail_list = create_detail_list(target_list, "は子を持たない空グループです。")
    return build_result(target_list, detail_list)
