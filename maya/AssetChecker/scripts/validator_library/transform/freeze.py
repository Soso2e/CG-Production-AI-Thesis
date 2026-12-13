# -*- coding: utf-8 -*-
"""フリーズされていないメッシュ（TRS/Shear がデフォルト値でないもの）を検出する."""

from validator_library.transform._helpers import get_mesh_transforms, is_frozen
from validator_library.Common import build_result, create_detail_list

name = "トランスフォーム"
tooltip = "フリーズ/余計な値を確認"


def execute():
    """フリーズチェックを実行する.

    Returns:
        ValidationResult: チェック結果。
    """
    target_list = [obj for obj in get_mesh_transforms() if not is_frozen(obj)]
    detail_list = create_detail_list(
        target_list,
        "はフリーズされていない、もしくは不要なトランスフォーム値が含まれています。"
    )
    return build_result(target_list, detail_list)
