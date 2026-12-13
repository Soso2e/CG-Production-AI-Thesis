# -*- coding: utf-8 -*-
"""Asset Checker のバリデーション契約を定義するモジュール."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
from typing import Final, TYPE_CHECKING

if TYPE_CHECKING:
    from framework.validators import Detail


@dataclass(frozen=True, slots=True)
class StateDesign:
    """状態の表示情報を保持するデータクラス."""

    text: str
    bg_color: str
    font_color: str


class ValidationState(Enum):
    """バリデーションの実行状態を表す列挙型."""

    PENDING = auto()
    RUNNING = auto()
    SUCCESS = auto()
    WARNING = auto()
    FAIL = auto()
    ERROR = auto()

    @property
    def design(self) -> StateDesign:
        """この状態に対応する表示情報を返す."""
        return STATE_DESIGN[self]


STATE_DESIGN: Final[dict[ValidationState, StateDesign]] = {
    ValidationState.PENDING: StateDesign("未実行", "#3A3A3A", "#CCCCCC"),
    ValidationState.RUNNING: StateDesign("確認中", "#7A5B24", "#FFF5D6"),
    ValidationState.SUCCESS: StateDesign("成功", "#2D6A46", "#E6F7EC"),
    ValidationState.WARNING: StateDesign("要確認", "#8F511A", "#FFF1E0"),
    ValidationState.FAIL: StateDesign("失敗", "#8C2D2D", "#FFEAEA"),
    ValidationState.ERROR: StateDesign("実行エラー", "#5C3A87", "#F2EAFF"),
}


class ValidationResult:
    """1つのバリデータの実行結果を保持するオブジェクト."""

    def __init__(
        self,
        state: ValidationState,
        message: str = "",
        details: list[Detail] | None = None,
    ) -> None:
        if not isinstance(state, ValidationState):
            raise TypeError("state は ValidationState である必要があります。")
        if not isinstance(message, str):
            raise TypeError("message は str である必要があります。")

        self.state = state
        self.message = message
        self.details = list(details or [])

    @classmethod
    def success(
        cls,
        message: str = "問題はありません。",
        details: list[Detail] | None = None,
    ) -> "ValidationResult":
        """成功結果を作成する."""
        return cls(ValidationState.SUCCESS, message, details)

    @classmethod
    def warning(
        cls,
        message: str = "確認を推奨する項目が見つかりました。",
        details: list[Detail] | None = None,
    ) -> "ValidationResult":
        """必須修正ではないが確認を推奨する結果を作成する."""
        return cls(ValidationState.WARNING, message, details)

    @classmethod
    def fail(
        cls,
        message: str = "問題が見つかりました。",
        details: list[Detail] | None = None,
    ) -> "ValidationResult":
        """アセット上の問題を表す失敗結果を作成する."""
        return cls(ValidationState.FAIL, message, details)

    @classmethod
    def error(
        cls,
        message: str = "バリデータの実行中にエラーが発生しました。",
        details: list[Detail] | None = None,
    ) -> "ValidationResult":
        """バリデータ自体の実行失敗を表す結果を作成する."""
        return cls(ValidationState.ERROR, message, details)
