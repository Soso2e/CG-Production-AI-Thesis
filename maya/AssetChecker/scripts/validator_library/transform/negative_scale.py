# -*- coding: utf-8 -*-
"""ワールド行列が反転しているメッシュ Transform を検出する."""

import maya.cmds as cmds

from framework.contracts import ValidationState
from framework.validators import Detail
from validator_library.Common import build_result, get_mesh_transforms_in_scene

name = "反転スケール"
tooltip = "親階層を含むワールド変換がミラー反転していないか確認します。"
order = 50
tags = ("transform", "scale", "mirror", "export")

_EPSILON = 1e-8


def _determinant_3x3(matrix: list[float]) -> float:
    return (
        matrix[0] * (matrix[5] * matrix[10] - matrix[6] * matrix[9])
        - matrix[1] * (matrix[4] * matrix[10] - matrix[6] * matrix[8])
        + matrix[2] * (matrix[4] * matrix[9] - matrix[5] * matrix[8])
    )


def execute():
    """ワールド行列の determinant が負のメッシュを検出する."""
    problems: list[tuple[str, float]] = []

    for transform in get_mesh_transforms_in_scene():
        matrix = cmds.xform(
            transform,
            query=True,
            matrix=True,
            worldSpace=True,
        ) or []
        if len(matrix) != 16:
            continue

        determinant = _determinant_3x3(matrix)
        if determinant < -_EPSILON:
            problems.append((transform, determinant))

    targets = [transform for transform, _ in problems]
    details = [
        Detail(
            asset=transform,
            issue=f"{transform} のワールド変換が反転しています。",
            hint=(
                f"determinant={determinant:.6g}。ミラーが意図的か確認し、"
                "書き出し前に履歴・法線・スケールを確認してください。"
            ),
        )
        for transform, determinant in problems
    ]
    return build_result(
        targets,
        details,
        issue_state=ValidationState.WARNING,
        message=f"反転スケールの可能性があるメッシュが {len(problems)} 件あります。",
    )
