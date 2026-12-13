# -*- coding: utf-8 -*-
"""ゼロ長エッジ（長さがほぼゼロのエッジ）を検出する."""

import maya.cmds as cmds

from validator_library.Common import build_component_result
from validator_library.topology._helpers import (
    edge_vertex_indices,
    find_zero_length_edges_om2,
    get_mesh_in_scene,
)

name = "ゼロ長エッジ"
tooltip = "ゼロ長に近いエッジが無いか確認"
order = 70
tags = ("topology", "edge", "degenerate")

_TOLERANCE = 1e-8


def execute():
    """ゼロ長エッジのチェックを実行する."""
    components_by_mesh: dict[str, set[str]] = {}

    for mesh in get_mesh_in_scene():
        om2_edges = find_zero_length_edges_om2(mesh, _TOLERANCE)
        if om2_edges is not None:
            for index in om2_edges:
                components_by_mesh.setdefault(mesh, set()).add(
                    f"{mesh}.e[{index}]"
                )
            continue

        edge_count = cmds.polyEvaluate(mesh, edge=True) or 0
        for index in range(edge_count):
            endpoints = edge_vertex_indices(mesh, index)
            if endpoints is None:
                continue
            vertex0, vertex1 = endpoints
            position0 = cmds.pointPosition(
                f"{mesh}.vtx[{vertex0}]",
                world=True,
            )
            position1 = cmds.pointPosition(
                f"{mesh}.vtx[{vertex1}]",
                world=True,
            )
            delta = [
                position0[axis] - position1[axis]
                for axis in range(3)
            ]
            if sum(value * value for value in delta) <= _TOLERANCE ** 2:
                components_by_mesh.setdefault(mesh, set()).add(
                    f"{mesh}.e[{index}]"
                )

    return build_component_result(
        components_by_mesh,
        "ゼロ長エッジ",
        "ゼロ長エッジが合計 {count} 件見つかりました。",
    )
