# -*- coding: utf-8 -*-
"""ネームスペース（: を含む）を持つノードを検出する."""

import maya.cmds as cmds
from validator_library.Common import build_result, create_detail_list

name = "ネームスペース"
tooltip = "ネームスペースを持つノードがシーン内にないか確認"


def execute():
    """ネームスペースチェックを実行する.

    Returns:
        ValidationResult: チェック結果。
    """
    target_list = sorted(
        node for node in (cmds.ls(long=True) or [])
        if ":" in node.split("|")[-1]
    )
    detail_list = create_detail_list(target_list, 'はネームスペース（":" を含む）を持っています。')
    return build_result(target_list, detail_list)
