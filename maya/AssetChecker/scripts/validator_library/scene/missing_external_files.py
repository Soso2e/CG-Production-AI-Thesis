# -*- coding: utf-8 -*-
"""テクスチャ・音声・Alembic・リファレンスの欠損パスを検出する."""

from __future__ import annotations

import glob
import os
import re
from collections.abc import Iterator

import maya.cmds as cmds

from framework.validators import Detail
from validator_library.Common import build_result

name = "外部ファイル欠損"
tooltip = "参照しているテクスチャ・音声・Alembic・リファレンスが存在するか確認します。"
order = 30
tags = ("scene", "path", "texture", "reference")

_NODE_PATH_ATTRIBUTES = (
    ("file", "fileTextureName", "テクスチャ"),
    ("aiImage", "filename", "Arnold Image"),
    ("audio", "filename", "音声"),
    ("AlembicNode", "abc_File", "Alembic"),
)
_SEQUENCE_TOKEN = re.compile(
    r"(<UDIM>|<uvtile>|<f\d*>|%\(UDIM\)d|#+)",
    re.IGNORECASE,
)


def _iter_external_paths() -> Iterator[tuple[str, str, str]]:
    """(対象ノード, 生パス, 種別) を列挙する."""
    for node_type, attribute, label in _NODE_PATH_ATTRIBUTES:
        try:
            nodes = cmds.ls(type=node_type, long=True) or []
        except Exception:
            continue

        for node in nodes:
            plug = f"{node}.{attribute}"
            try:
                if not cmds.objExists(plug):
                    continue
                raw_path = cmds.getAttr(plug)
            except Exception:
                continue
            if isinstance(raw_path, str) and raw_path.strip():
                yield node, raw_path.strip(), label

    try:
        reference_nodes = cmds.ls(type="reference") or []
    except Exception:
        reference_nodes = []

    for reference_node in reference_nodes:
        if reference_node == "sharedReferenceNode":
            continue
        try:
            raw_path = cmds.referenceQuery(
                reference_node,
                filename=True,
                unresolvedName=True,
                withoutCopyNumber=True,
            )
        except Exception:
            continue
        if isinstance(raw_path, str) and raw_path.strip():
            yield reference_node, raw_path.strip(), "リファレンス"


def _resolve_path(raw_path: str) -> str:
    expanded = os.path.expandvars(os.path.expanduser(raw_path))
    if os.path.isabs(expanded):
        return os.path.normpath(expanded)

    try:
        expanded = cmds.workspace(expandName=expanded)
    except Exception:
        pass
    return os.path.normpath(expanded)


def _path_exists(resolved_path: str) -> bool:
    pattern = _SEQUENCE_TOKEN.sub("*", resolved_path)
    if pattern != resolved_path:
        return bool(glob.glob(pattern))
    return os.path.exists(resolved_path)


def execute():
    """外部ファイルの存在を検証する."""
    missing: list[tuple[str, str, str, str]] = []
    seen: set[tuple[str, str]] = set()

    for node, raw_path, label in _iter_external_paths():
        key = (node, raw_path)
        if key in seen:
            continue
        seen.add(key)

        resolved_path = _resolve_path(raw_path)
        if not _path_exists(resolved_path):
            missing.append((node, raw_path, resolved_path, label))

    targets = [node for node, _, _, _ in missing]
    details = [
        Detail(
            asset=node,
            issue=f"{label}ファイルが見つかりません: {raw_path}",
            hint=f"解決先: {resolved_path}",
        )
        for node, raw_path, resolved_path, label in missing
    ]
    return build_result(
        targets,
        details,
        message=f"欠損している外部ファイル参照が {len(missing)} 件見つかりました。",
    )
