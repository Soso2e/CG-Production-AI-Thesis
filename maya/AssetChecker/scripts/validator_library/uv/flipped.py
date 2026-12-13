# -*- coding: utf-8 -*-
"""反転 UV（符号付き面積が負のフェース）を検出する."""

from validator_library.Common import build_component_result
from validator_library.uv._helpers import (
    get_mesh_shapes,
    iter_face_uv_points,
    polygon_signed_area,
)

name = "UV反転"
tooltip = "UVが反転していないかフェース単位で確認"
order = 50
tags = ("uv", "face", "flipped")

_EPSILON = 1e-10


def execute():
    """Maya APIのローカル頂点順を使ってUV反転を検出する."""
    components_by_mesh: dict[str, set[str]] = {}

    for shape in get_mesh_shapes():
        for face_index, uv_points in iter_face_uv_points(shape):
            if uv_points and polygon_signed_area(uv_points) < -_EPSILON:
                components_by_mesh.setdefault(shape, set()).add(
                    f"{shape}.f[{face_index}]"
                )

    return build_component_result(
        components_by_mesh,
        "UV反転フェース",
        "UV反転フェースが合計 {count} 件見つかりました。",
    )
