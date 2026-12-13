# -*- coding: utf-8 -*-
"""シーンに記録された不明プラグインを検出する."""

import maya.cmds as cmds

from framework.validators import Detail
from validator_library.Common import build_result

name = "不明プラグイン"
tooltip = "現在の環境で解決できないプラグイン情報を検出します。"
order = 20
tags = ("scene", "plugin", "dependency")


def execute():
    """不明プラグイン情報を検出する."""
    # コマンド自体の失敗を成功扱いにしない。例外は上位の実行UIで
    # ValidationState.ERRORとして表示される。
    plugins = cmds.unknownPlugin(query=True, list=True) or []

    target_list = sorted(set(plugins))
    details = [
        Detail(
            issue=f"{plugin} が不明プラグインとしてシーンに記録されています。",
            hint="制作環境に必要なプラグインか確認し、不要なら unknownPlugin から削除してください。",
        )
        for plugin in target_list
    ]
    return build_result(
        target_list,
        details,
        message=f"不明プラグインが {len(target_list)} 件見つかりました。",
    )
