# -*- coding: utf-8 -*-
"""T字頂点（T-Vertex）の疑いがある箇所を検出する."""

from typing import Dict

import maya.cmds as cmds

from framework.contracts import ValidationState
from validator_library.Common import build_component_result
from validator_library.topology._helpers import (
    build_edge_endpoints,
    find_t_vertices_fast,
    get_mesh_in_scene,
    get_mesh_points_and_edges_om2,
    get_vertex_position_cached,
)

name = "T字頂点"
tooltip = "ヒューリスティックでT字頂点の疑いがある箇所を検出"
order = 90
tags = ("topology", "vertex", "t-vertex", "review")


def execute():
    """T字頂点の疑いがある箇所を要確認として検出する."""
    components_by_mesh: dict[str, set[str]] = {}

    for mesh in get_mesh_in_scene():
        om2_data = get_mesh_points_and_edges_om2(mesh)
        if om2_data is not None:
            points, edges = om2_data
        else:
            vertex_count = cmds.polyEvaluate(mesh, vertex=True) or 0
            edge_endpoints = build_edge_endpoints(mesh)
            position_cache: Dict[int, list[float]] = {}
            points = [
                get_vertex_position_cached(mesh, vertex, position_cache)
                for vertex in range(vertex_count)
            ]
            edges = list(edge_endpoints.values())

        for vertex in find_t_vertices_fast(points, edges):
            components_by_mesh.setdefault(mesh, set()).add(
                f"{mesh}.vtx[{vertex}]"
            )

    return build_component_result(
        components_by_mesh,
        "T字頂点の疑い",
        "T字頂点の疑いがある頂点が合計 {count} 件あります。",
        issue_state=ValidationState.WARNING,
    )
