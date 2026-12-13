# -*- coding: utf-8 -*-
"""UV シェル同士の重なりを AABB で近似検出する."""

from framework.contracts import ValidationState
from framework.validators import Detail
from validator_library.Common import build_result
from validator_library.uv._helpers import (
    get_mesh_shapes,
    get_parent_transform,
    get_uv_shell_aabbs,
    has_overlapping_uv_aabbs,
)

name = "UV重なり"
tooltip = "AABB近似でUVシェルの重なり候補を検出"
order = 40
tags = ("uv", "overlap", "review")

_MIN_OVERLAP_AREA = 1e-6


def execute():
    """UV 重なり候補を要確認として検出する.

    Returns:
        ValidationResult: チェック結果。
    """
    problems: list[str] = []
    seen: set[str] = set()

    for shape in get_mesh_shapes():
        shell_aabbs = get_uv_shell_aabbs(shape)
        if not has_overlapping_uv_aabbs(
            shell_aabbs,
            min_overlap_area=_MIN_OVERLAP_AREA,
        ):
            continue

        parent = get_parent_transform(shape)
        if parent and parent not in seen:
            seen.add(parent)
            problems.append(parent)

    details = [
        Detail(
            asset=target,
            issue=f"{target} にUVシェル重なりの候補があります。",
            hint="AABBによる近似判定のため、UV Editorで実際の重なりを確認してください。",
        )
        for target in problems
    ]
    return build_result(
        problems,
        details,
        issue_state=ValidationState.WARNING,
        message=f"UV重なり候補が {len(problems)} メッシュ見つかりました。",
    )
