# -*- coding: utf-8 -*-
"""不足プラグインなどに由来する unknown 系ノードを検出する."""

import maya.cmds as cmds

from framework.validators import Detail
from validator_library.Common import build_result

name = "不明ノード"
tooltip = "unknown / unknownDag / unknownTransform ノードを検出します。"
order = 10
tags = ("scene", "cleanup", "plugin")


def execute():
    """不明ノードを検出する."""
    nodes: set[str] = set()
    for node_type in ("unknown", "unknownDag", "unknownTransform"):
        try:
            nodes.update(cmds.ls(type=node_type, long=True) or [])
        except Exception:
            continue

    target_list = sorted(nodes)
    details = [
        Detail(
            asset=node,
            issue=f"{node} は Maya が型を解決できない不明ノードです。",
            hint="必要なプラグインを読み込むか、不要なノードなら内容を確認して削除してください。",
        )
        for node in target_list
    ]
    return build_result(
        target_list,
        details,
        message=f"不明ノードが {len(target_list)} 件見つかりました。",
    )
