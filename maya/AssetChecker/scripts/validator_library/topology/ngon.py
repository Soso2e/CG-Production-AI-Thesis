# -*- coding: utf-8 -*-
"""Nゴン（頂点数が5以上のフェース）を検出する."""

import maya.cmds as cmds

from validator_library.Common import build_component_result
from validator_library.topology._helpers import find_ngon_faces_om2, get_mesh_in_scene

name = "Nゴン"
tooltip = "5角形以上の多角形がないか確認"
order = 10
tags = ("topology", "face", "ngon")


def execute():
    """Nゴンのチェックを実行する."""
    components_by_mesh: dict[str, set[str]] = {}

    for mesh in get_mesh_in_scene():
        om2_faces = find_ngon_faces_om2(mesh)
        if om2_faces is not None:
            for index in om2_faces:
                components_by_mesh.setdefault(mesh, set()).add(
                    f"{mesh}.f[{index}]"
                )
            continue

        face_count = cmds.polyEvaluate(mesh, face=True) or 0
        for index in range(face_count):
            info = cmds.polyInfo(
                f"{mesh}.f[{index}]",
                faceToVertex=True,
            )
            if not info:
                continue
            after_colon = info[0].split(":", 1)[1]
            vertex_indices = [
                token
                for token in after_colon.strip().split()
                if token.lstrip("-").isdigit()
            ]
            if len(vertex_indices) > 4:
                components_by_mesh.setdefault(mesh, set()).add(
                    f"{mesh}.f[{index}]"
                )

    return build_component_result(
        components_by_mesh,
        "Nゴン",
        "Nゴンが合計 {count} 件見つかりました。",
    )
