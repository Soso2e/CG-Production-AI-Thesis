# -*- coding: utf-8 -*-
"""非マニフォールドエッジを検出する."""

import maya.cmds as cmds

from validator_library.Common import build_component_result
from validator_library.topology._helpers import component_suffixes, get_mesh_in_scene

name = "ノンマニフォールド(エッジ)"
tooltip = "ノンマニフォールドなエッジが無いか確認"
order = 50
tags = ("topology", "edge", "nonmanifold")


def execute():
    """非マニフォールドエッジのチェックを実行する."""
    components_by_mesh: dict[str, set[str]] = {}

    for mesh in get_mesh_in_scene():
        for line in cmds.polyInfo(mesh, nonManifoldEdges=True) or []:
            for suffix in component_suffixes(line, "e"):
                components_by_mesh.setdefault(mesh, set()).add(f"{mesh}{suffix}")

    return build_component_result(
        components_by_mesh,
        "ノンマニフォールドエッジ",
        "ノンマニフォールドエッジが合計 {count} 件見つかりました。",
    )
