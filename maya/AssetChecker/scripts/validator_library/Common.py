# -*- coding: utf-8 -*-
"""validator_library 共通ユーティリティ関数モジュール."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

import maya.cmds as cmds

from framework.contracts import ValidationResult, ValidationState
from framework.validators import Detail


def get_mesh_shapes_in_scene() -> list[str]:
    """非中間メッシュシェイプのフルパス一覧を返す."""
    return cmds.ls(type="mesh", ni=True, long=True) or []


def get_mesh_transforms_in_scene() -> list[str]:
    """非中間メッシュの親 Transform 一覧を返す."""
    result: set[str] = set()
    for shape in get_mesh_shapes_in_scene():
        parents = cmds.listRelatives(shape, parent=True, fullPath=True) or []
        if parents:
            result.add(parents[0])
    return sorted(result)


def get_joint_in_scene() -> list[str]:
    """ジョイントノードのフルパス一覧を返す."""
    return cmds.ls(type="joint", long=True) or []


def get_parent_transform(shape: str) -> str:
    """シェイプの親 Transform を返す。見つからなければ shape を返す."""
    return (cmds.listRelatives(shape, parent=True, fullPath=True) or [shape])[0]


def create_detail_list(
    target_list: list[str],
    message: str | Sequence[str],
    is_multi_check: bool = False,
) -> list[Detail]:
    """対象ノードとメッセージから Detail 一覧を生成する."""
    if is_multi_check:
        if isinstance(message, str):
            raise TypeError(
                "is_multi_check=True のとき message は文字列以外の Sequence[str] が必要です。"
            )
        if len(target_list) != len(message):
            raise ValueError(
                "target_list と message の要素数が一致していません: "
                f"{len(target_list)} != {len(message)}"
            )
        return [
            Detail(asset=target, issue=f"{target} {issue}")
            for target, issue in zip(target_list, message)
        ]

    if not isinstance(message, str):
        raise TypeError("is_multi_check=False のとき message は str が必要です。")

    return [
        Detail(asset=target, issue=f"{target} {message}")
        for target in target_list
    ]


def build_result(
    target_list: list[str],
    detail_list: list[Detail],
    issue_state: ValidationState = ValidationState.FAIL,
    message: str = "問題が見つかりました。",
) -> ValidationResult:
    """検出対象の有無から SUCCESS / WARNING / FAIL の結果を作成する."""
    if not target_list:
        if detail_list:
            raise ValueError("target_list が空のとき detail_list も空である必要があります。")
        return ValidationResult.success()

    if not detail_list:
        raise ValueError("問題がある場合は detail_list が必要です。")
    if issue_state not in {ValidationState.WARNING, ValidationState.FAIL}:
        raise ValueError("issue_state は WARNING または FAIL が必要です。")

    return ValidationResult(issue_state, message, detail_list)


def build_component_result(
    components_by_mesh: Mapping[str, Iterable[str]],
    issue_label: str,
    summary_message: str,
    issue_state: ValidationState = ValidationState.FAIL,
) -> ValidationResult:
    """メッシュ単位で詳細をまとめ、該当コンポーネントを選択可能な結果を作る."""
    details: list[Detail] = []
    targets: list[str] = []
    total_count = 0

    for mesh in sorted(components_by_mesh):
        components = tuple(sorted(set(components_by_mesh[mesh])))
        if not components:
            continue
        parent = get_parent_transform(mesh)
        targets.append(parent)
        total_count += len(components)
        details.append(
            Detail(
                asset=parent,
                components=components,
                issue=f"{parent} に{issue_label}が {len(components)} 件あります。",
                hint="対象の「選択」で該当コンポーネントをまとめて選択できます。",
            )
        )

    return build_result(
        list(dict.fromkeys(targets)),
        details,
        issue_state=issue_state,
        message=summary_message.format(count=total_count),
    )
