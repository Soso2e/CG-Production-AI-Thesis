# -*- coding: utf-8 -*-
"""デフォルトマテリアルが割り当てられているメッシュを検出する."""

from framework.contracts import ValidationState
from framework.validators import Detail
from validator_library.Common import (
    build_result,
    get_mesh_shapes_in_scene,
    get_parent_transform,
)

name = "デフォルトマテリアル"
tooltip = "initialShadingGroup が割り当てられたメッシュを確認します。"
order = 10
tags = ("material", "shading", "lookdev")

import maya.cmds as cmds


def execute():
    """initialShadingGroup 接続を検出する."""
    problems: list[tuple[str, str]] = []

    for shape in get_mesh_shapes_in_scene():
        shading_groups = set(
            cmds.listConnections(shape, type="shadingEngine") or []
        )
        if "initialShadingGroup" in shading_groups:
            problems.append((get_parent_transform(shape), shape))

    targets = [transform for transform, _ in problems]
    details = [
        Detail(
            asset=transform,
            issue=f"{transform} にデフォルトマテリアルが割り当てられています。",
            hint="意図したルックでなければ専用マテリアルを割り当ててください。",
        )
        for transform, _ in problems
    ]
    return build_result(
        targets,
        details,
        issue_state=ValidationState.WARNING,
        message=f"デフォルトマテリアル使用メッシュが {len(problems)} 件あります。",
    )
