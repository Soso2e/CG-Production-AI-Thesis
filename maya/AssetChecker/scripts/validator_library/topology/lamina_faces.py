# -*- coding: utf-8 -*-
"""ラミナフェース（二重面）を検出する."""

import maya.cmds as cmds

from validator_library.Common import build_component_result
from validator_library.topology._helpers import component_suffixes, get_mesh_in_scene

name = "ラミナフェース"
tooltip = "ラミナフェースを持つOBJがシーン内にないか確認"
order = 30
tags = ("topology", "face", "lamina")


def execute():
    """ラミナフェースのチェックを実行する."""
    components_by_mesh: dict[str, set[str]] = {}

    for mesh in get_mesh_in_scene():
        for line in cmds.polyInfo(mesh, laminaFaces=True) or []:
            for suffix in component_suffixes(line, "f"):
                components_by_mesh.setdefault(mesh, set()).add(f"{mesh}{suffix}")

    return build_component_result(
        components_by_mesh,
        "ラミナフェース",
        "ラミナフェースが合計 {count} 件見つかりました。",
    )
