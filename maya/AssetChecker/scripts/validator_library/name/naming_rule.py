# -*- coding: utf-8 -*-
"""ノード命名規則（使用文字・アンダースコアルール）を検証する."""

import maya.cmds as cmds
import re
from validator_library.Common import build_result, create_detail_list

name = "ノード命名規則"
tooltip = "名前がルール通りか確認"

_ALLOWED = re.compile(r"^[A-Za-z0-9_]+$")
_EXCLUDE = {"persp", "top", "front", "side"}


def _get_targets() -> list[str]:
    """Mesh / Joint / Transform の Transform フルパスをまとめて取得する.

    Returns:
        list[str]: フルパスリスト（標準カメラを除外）。
    """
    result: set[str] = set()
    for shape in cmds.ls(type="mesh", ni=True, long=True) or []:
        parents = cmds.listRelatives(shape, parent=True, fullPath=True) or []
        if parents:
            result.add(parents[0])
    result.update(cmds.ls(type="joint", long=True) or [])
    result.update(cmds.ls(type="transform", long=True) or [])
    return sorted(obj for obj in result if obj.split("|")[-1] not in _EXCLUDE)


def execute():
    """命名規則チェックを実行する.

    Returns:
        ValidationResult: チェック結果。
    """
    code_to_message = {
        0: "は許可されない文字（A-Z, a-z, 0-9, _ 以外）を含んでいます。",
        1: "の先頭または末尾にアンダースコアがあります（禁止）。",
        2: "に連続アンダースコア（__）が含まれています（禁止）。",
        3: "にアンダースコアが含まれていません（単語区切りとして最低1つ必要）。",
    }

    target_list: list[str] = []
    message_list: list[str] = []

    for obj in _get_targets():
        short_name = obj.split("|")[-1]
        code: int | None = None

        if not _ALLOWED.match(short_name):
            code = 0
        elif short_name.startswith("_") or short_name.endswith("_"):
            code = 1
        elif "__" in short_name:
            code = 2
        elif "_" not in short_name:
            code = 3

        if code is not None:
            target_list.append(obj)
            message_list.append(code_to_message[code])

    detail_list = create_detail_list(target_list, message_list, is_multi_check=True)
    return build_result(target_list, detail_list)
