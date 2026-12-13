# -*- coding: utf-8 -*-
"""後方互換用のバリデーション結果モジュール.

結果モデル本体は ``framework.contracts`` にあります。既存の UI・バリデータからの
``ui.validation_result`` import を壊さないため、このモジュールで再公開します。
"""

from framework.contracts import (
    STATE_DESIGN,
    StateDesign,
    ValidationResult,
    ValidationState,
)

__all__ = [
    "STATE_DESIGN",
    "StateDesign",
    "ValidationResult",
    "ValidationState",
]
