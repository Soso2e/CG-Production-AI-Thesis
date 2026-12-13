# -*- coding: utf-8 -*-
"""UV が [0, 1] 範囲外にあるオブジェクトを検出する."""

from validator_library.uv._helpers import (
    get_all_uv_coords,
    get_mesh_shapes,
    get_parent_transform,
)
from validator_library.Common import build_result, create_detail_list

name = "UV（0-1範囲外）"
tooltip = "UVが0-1範囲か確認"

_EPS = 1e-5


def execute():
    """UV 範囲外チェックを実行する.

    Returns:
        ValidationResult: チェック結果。
    """
    result_list: list[str] = []
    seen: set[str] = set()

    for shape in get_mesh_shapes():
        uv_coords = get_all_uv_coords(shape)
        if not uv_coords:
            continue
        for u_val, v_val in uv_coords:
            if (
                u_val < -_EPS
                or u_val > 1.0 + _EPS
                or v_val < -_EPS
                or v_val > 1.0 + _EPS
            ):
                parent = get_parent_transform(shape)
                if parent and parent not in seen:
                    seen.add(parent)
                    result_list.append(parent)
                break  # 1つでも範囲外があれば即追加

    detail_list = create_detail_list(result_list, "のUVが0-1範囲外にあります。")
    return build_result(result_list, detail_list)
