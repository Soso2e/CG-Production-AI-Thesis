# -*- coding: utf-8 -*-
"""transform カテゴリ内の共有ヘルパー関数.

このファイルは _ で始まるためローダーのスキャン対象外です。
"""

from __future__ import annotations

from collections.abc import Sequence

import maya.cmds as cmds

_TRANSFORM_TOLERANCE = 1e-6


def get_mesh_transforms() -> list[str]:
    """非中間メッシュの親 Transform フルパス一覧を返す."""
    result: set[str] = set()
    for shape in cmds.ls(type="mesh", ni=True, long=True) or []:
        parents = cmds.listRelatives(shape, parent=True, fullPath=True) or []
        if parents:
            result.add(parents[0])
    return sorted(result)


def get_joints() -> list[str]:
    """ジョイントノードのフルパス一覧を返す."""
    return cmds.ls(type="joint", long=True) or []


def _values_nearly_equal(
    actual: Sequence[float],
    expected: Sequence[float],
    tolerance: float = _TRANSFORM_TOLERANCE,
) -> bool:
    """浮動小数点の微小誤差を許容して値列を比較する."""
    return len(actual) == len(expected) and all(
        abs(float(current) - float(reference)) <= tolerance
        for current, reference in zip(actual, expected)
    )


def is_frozen(obj: str, tolerance: float = _TRANSFORM_TOLERANCE) -> bool:
    """Transform が実用上 Freeze されているかを確認する.

    Maya内部の浮動小数点残差を考慮し、TRS/Shearを許容誤差付きで判定する。
    """
    translate = cmds.getAttr(obj + ".translate")[0]
    rotate = cmds.getAttr(obj + ".rotate")[0]
    scale = cmds.getAttr(obj + ".scale")[0]
    shear = cmds.getAttr(obj + ".shear")[0]
    return (
        _values_nearly_equal(translate, (0.0, 0.0, 0.0), tolerance)
        and _values_nearly_equal(rotate, (0.0, 0.0, 0.0), tolerance)
        and _values_nearly_equal(scale, (1.0, 1.0, 1.0), tolerance)
        and _values_nearly_equal(shear, (0.0, 0.0, 0.0), tolerance)
    )


def collect_asset_roots() -> list[str]:
    """メッシュ子孫を持つ最上位 Transform（アセット Root）を列挙する."""
    asset_roots: set[str] = set()
    for mesh_parent in get_mesh_transforms():
        top = mesh_parent
        while True:
            parents = cmds.listRelatives(top, parent=True, fullPath=True) or []
            if not parents:
                break
            parent = parents[0]
            if cmds.listRelatives(parent, ad=True, type="mesh"):
                top = parent
            else:
                break
        asset_roots.add(top)
    return sorted(asset_roots)


def pivot_nearly_zero(values, tolerance: float) -> bool:
    """全値の絶対値が tolerance 以下かを判定する."""
    return all(abs(v) <= tolerance for v in values)
