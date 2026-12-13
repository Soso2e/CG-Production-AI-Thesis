# -*- coding: utf-8 -*-
"""非マニフォールド頂点を検出する."""

import maya.cmds as cmds

from validator_library.Common import build_component_result
from validator_library.topology._helpers import component_suffixes, get_mesh_in_scene

name = "ノンマニフォールド(ジオメトリ)"
tooltip = "ノンマニフォールドな頂点が無いか確認"
order = 40
tags = ("topology", "vertex", "nonmanifold")


def execute():
    """非マニフォールド頂点のチェックを実行する."""
    components_by_mesh: dict[str, set[str]] = {}

    for mesh in get_mesh_in_scene():
        for line in cmds.polyInfo(mesh, nonManifoldVertices=True) or []:
            for suffix in component_suffixes(line, "vtx"):
                components_by_mesh.setdefault(mesh, set()).add(f"{mesh}{suffix}")

    return build_component_result(
        components_by_mesh,
        "ノンマニフォールド頂点",
        "ノンマニフォールド頂点が合計 {count} 件見つかりました。",
    )
