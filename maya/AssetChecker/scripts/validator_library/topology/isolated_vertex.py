# -*- coding: utf-8 -*-
"""孤立頂点（接続エッジ数が0の頂点）を検出する."""

import maya.cmds as cmds

from validator_library.Common import build_component_result
from validator_library.topology._helpers import (
    find_isolated_vertices_om2,
    get_mesh_in_scene,
    vertex_edge_ids,
)

name = "孤立頂点"
tooltip = "孤立頂点が無いか確認"
order = 100
tags = ("topology", "vertex", "isolated")


def execute():
    """孤立頂点のチェックを実行する."""
    components_by_mesh: dict[str, set[str]] = {}

    for mesh in get_mesh_in_scene():
        om2_verts = find_isolated_vertices_om2(mesh)
        if om2_verts is not None:
            for index in om2_verts:
                components_by_mesh.setdefault(mesh, set()).add(
                    f"{mesh}.vtx[{index}]"
                )
            continue

        vertex_count = cmds.polyEvaluate(mesh, vertex=True) or 0
        for index in range(vertex_count):
            if not vertex_edge_ids(mesh, index):
                components_by_mesh.setdefault(mesh, set()).add(
                    f"{mesh}.vtx[{index}]"
                )

    return build_component_result(
        components_by_mesh,
        "孤立頂点",
        "孤立頂点が合計 {count} 件見つかりました。",
    )
