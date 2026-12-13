# -*- coding: utf-8 -*-
"""1メッシュに複数の Shading Engine が接続された状態を検出する."""

import maya.cmds as cmds

from framework.contracts import ValidationState
from framework.validators import Detail
from validator_library.Common import (
    build_result,
    get_mesh_shapes_in_scene,
    get_parent_transform,
)

name = "複数マテリアル"
tooltip = "1メッシュ内の複数マテリアル割り当てを確認します。"
order = 20
tags = ("material", "shading", "export")


def execute():
    """複数 Shading Engine 接続を検出する."""
    problems: list[tuple[str, list[str]]] = []

    for shape in get_mesh_shapes_in_scene():
        shading_groups = sorted(
            set(cmds.listConnections(shape, type="shadingEngine") or [])
        )
        if len(shading_groups) > 1:
            problems.append((get_parent_transform(shape), shading_groups))

    targets = [transform for transform, _ in problems]
    details = [
        Detail(
            asset=transform,
            issue=f"{transform} に {len(groups)} 個のマテリアル割り当てがあります。",
            hint="仕様上必要か確認してください: " + ", ".join(groups),
        )
        for transform, groups in problems
    ]
    return build_result(
        targets,
        details,
        issue_state=ValidationState.WARNING,
        message=f"複数マテリアルを持つメッシュが {len(problems)} 件あります。",
    )
