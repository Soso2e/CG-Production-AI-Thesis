# -*- coding: utf-8 -*-
"""オープンエッジ（接続フェース数が2未満のエッジ）を検出する."""

import maya.cmds as cmds

from validator_library.Common import build_component_result
from validator_library.topology._helpers import (
    find_open_edges_om2,
    get_mesh_in_scene,
    ints_after_colon,
)

name = "オープンエッジ"
tooltip = "境界エッジ(穴)が無いか確認"
order = 60
tags = ("topology", "edge", "boundary")


def execute():
    """オープンエッジのチェックを実行する."""
    components_by_mesh: dict[str, set[str]] = {}

    for mesh in get_mesh_in_scene():
        om2_edges = find_open_edges_om2(mesh)
        if om2_edges is not None:
            for index in om2_edges:
                components_by_mesh.setdefault(mesh, set()).add(
                    f"{mesh}.e[{index}]"
                )
            continue

        edge_count = cmds.polyEvaluate(mesh, edge=True) or 0
        for index in range(edge_count):
            component = f"{mesh}.e[{index}]"
            info = cmds.polyInfo(component, edgeToFace=True)
            if not info or len(ints_after_colon(info[0])) < 2:
                components_by_mesh.setdefault(mesh, set()).add(component)

    return build_component_result(
        components_by_mesh,
        "オープンエッジ",
        "オープンエッジが合計 {count} 件見つかりました。",
    )
