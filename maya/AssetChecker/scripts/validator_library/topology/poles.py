# -*- coding: utf-8 -*-
"""接続エッジ数が閾値を超える高バレンス頂点を検出する."""

import maya.cmds as cmds

from framework.contracts import ValidationState
from validator_library.Common import build_component_result
from validator_library.topology._helpers import (
    find_pole_vertices_om2,
    get_mesh_in_scene,
    vertex_edge_ids,
)

name = "ポール"
tooltip = "接続数が多い頂点を要確認として検出"
order = 80
tags = ("topology", "vertex", "pole", "review")

_THRESHOLD = 5


def execute():
    """高バレンス頂点を要確認として検出する."""
    components_by_mesh: dict[str, set[str]] = {}

    for mesh in get_mesh_in_scene():
        om2_verts = find_pole_vertices_om2(mesh, _THRESHOLD)
        if om2_verts is not None:
            for index in om2_verts:
                components_by_mesh.setdefault(mesh, set()).add(
                    f"{mesh}.vtx[{index}]"
                )
            continue

        vertex_count = cmds.polyEvaluate(mesh, vertex=True) or 0
        for index in range(vertex_count):
            if len(vertex_edge_ids(mesh, index)) > _THRESHOLD:
                components_by_mesh.setdefault(mesh, set()).add(
                    f"{mesh}.vtx[{index}]"
                )

    return build_component_result(
        components_by_mesh,
        "高バレンス頂点",
        "確認を推奨する高バレンス頂点が合計 {count} 件あります。",
        issue_state=ValidationState.WARNING,
    )
