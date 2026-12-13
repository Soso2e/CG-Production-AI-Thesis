# -*- coding: utf-8 -*-
"""ゼロ面積フェース（面積がほぼゼロのフェース）を検出する."""

import maya.cmds as cmds

from validator_library.Common import build_component_result
from validator_library.topology._helpers import (
    find_zero_area_faces_om2,
    get_face_area,
    get_mesh_in_scene,
)

name = "ゼロ面積フェース"
tooltip = "ゼロ面積に近いフェースが無いか確認"
order = 20
tags = ("topology", "face", "degenerate")

_TOLERANCE = 1e-8


def execute():
    """ゼロ面積フェースのチェックを実行する."""
    components_by_mesh: dict[str, set[str]] = {}

    for mesh in get_mesh_in_scene():
        om2_faces = find_zero_area_faces_om2(mesh, _TOLERANCE)
        if om2_faces is not None:
            for index in om2_faces:
                components_by_mesh.setdefault(mesh, set()).add(
                    f"{mesh}.f[{index}]"
                )
            continue

        face_count = cmds.polyEvaluate(mesh, face=True) or 0
        for index in range(face_count):
            area = get_face_area(mesh, index)
            if area is not None and area <= _TOLERANCE:
                components_by_mesh.setdefault(mesh, set()).add(
                    f"{mesh}.f[{index}]"
                )

    return build_component_result(
        components_by_mesh,
        "面積がほぼゼロのフェース",
        "ゼロ面積フェースが合計 {count} 件見つかりました。",
    )
