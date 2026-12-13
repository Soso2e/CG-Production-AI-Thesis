# -*- coding: utf-8 -*-
"""1つの Transform に複数の表示メッシュ Shape がある状態を検出する."""

import maya.cmds as cmds

from framework.validators import Detail
from validator_library.Common import build_result

name = "複数メッシュShape"
tooltip = "1つの Transform に複数の非中間 mesh Shape がないか確認します。"
order = 10
tags = ("geometry", "shape", "export")


def _visible_mesh_shapes(transform: str) -> list[str]:
    shapes = cmds.listRelatives(
        transform,
        shapes=True,
        fullPath=True,
    ) or []
    result: list[str] = []

    for shape in shapes:
        if cmds.nodeType(shape) != "mesh":
            continue
        try:
            if cmds.getAttr(f"{shape}.intermediateObject"):
                continue
        except Exception:
            pass
        result.append(shape)
    return result


def execute():
    """複数の表示 mesh Shape を持つ Transform を検出する."""
    problems: list[tuple[str, list[str]]] = []

    for transform in cmds.ls(type="transform", long=True) or []:
        shapes = _visible_mesh_shapes(transform)
        if len(shapes) > 1:
            problems.append((transform, shapes))

    targets = [transform for transform, _ in problems]
    details = [
        Detail(
            asset=transform,
            issue=f"{transform} に表示メッシュShapeが {len(shapes)} 個あります。",
            hint="書き出し仕様を確認し、必要なら Transform を分離してください: "
            + ", ".join(shapes),
        )
        for transform, shapes in problems
    ]
    return build_result(
        targets,
        details,
        message=f"複数メッシュShapeを持つ Transform が {len(problems)} 件見つかりました。",
    )
