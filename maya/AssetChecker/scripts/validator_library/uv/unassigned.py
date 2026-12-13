# -*- coding: utf-8 -*-
"""UV が未割り当てのフェースを検出する."""

from validator_library.Common import build_component_result
from validator_library.uv._helpers import get_mesh_shapes, iter_face_uv_points

name = "未割り当てUV"
tooltip = "UVが一部または全部未割り当てのフェースが無いか確認"
order = 20
tags = ("uv", "face", "unassigned")


def execute():
    """UVが完全に割り当てられていないフェースを検出する."""
    components_by_mesh: dict[str, set[str]] = {}

    for shape in get_mesh_shapes():
        for face_index, uv_points in iter_face_uv_points(shape):
            if not uv_points:
                components_by_mesh.setdefault(shape, set()).add(
                    f"{shape}.f[{face_index}]"
                )

    return build_component_result(
        components_by_mesh,
        "UV未割り当てフェース",
        "UV未割り当てフェースが合計 {count} 件見つかりました。",
    )
