# -*- coding: utf-8 -*-
"""Mesh / Joint / Transform の短名が重複するノードを検出する."""

import maya.cmds as cmds
from validator_library.Common import build_result, create_detail_list

name = "重複した名前"
tooltip = "重複した名前のノードがシーン内にないか確認"


def _get_targets() -> list[str]:
    """Mesh / Joint / Transform の Transform フルパスをまとめて取得する.

    Returns:
        list[str]: フルパスリスト。
    """
    result: set[str] = set()
    for shape in cmds.ls(type="mesh", ni=True, long=True) or []:
        parents = cmds.listRelatives(shape, parent=True, fullPath=True) or []
        if parents:
            result.add(parents[0])
    result.update(cmds.ls(type="joint", long=True) or [])
    result.update(cmds.ls(type="transform", long=True) or [])
    return sorted(result)


def execute():
    """重複した名前チェックを実行する.

    Returns:
        ValidationResult: チェック結果。
    """
    name_dict: dict[str, list[str]] = {}
    for full_path in _get_targets():
        short_name = full_path.split("|")[-1]
        name_dict.setdefault(short_name, []).append(full_path)

    target_list = sorted(
        path for paths in name_dict.values() if len(paths) > 1 for path in paths
    )
    detail_list = create_detail_list(target_list, "は短名が重複しています。")
    return build_result(target_list, detail_list)
