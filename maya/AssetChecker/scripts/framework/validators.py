# -*- coding: utf-8 -*-
"""Maya Asset Validator 用の基底クラス・汎用ラッパーモジュール."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from framework.contracts import ValidationResult


@dataclass
class Detail:
    """バリデーション結果の詳細情報."""

    asset: str = ""
    issue: str = ""
    hint: str = ""
    components: tuple[str, ...] = ()
    fixer: Callable[[], None] | None = field(
        default=None,
        repr=False,
        compare=False,
    )

    @property
    def can_fix(self) -> bool:
        """自動修正処理を持つか返す."""
        return callable(self.fixer)

    @property
    def selection_targets(self) -> tuple[str, ...]:
        """選択対象を返す。コンポーネントがあればそちらを優先する."""
        if self.components:
            return self.components
        if self.asset and self.asset != "None":
            return (self.asset,)
        return ()

    @property
    def has_selection(self) -> bool:
        """Maya 上で選択できる対象を持つか返す."""
        return bool(self.selection_targets)

    def select(self) -> bool:
        """Maya 上で対象オブジェクトまたはコンポーネントを選択する."""
        import maya.cmds as cmds

        if not self.has_selection:
            print("[Detail.select] 選択対象が設定されていません。")
            return False

        candidates: list[str] = []
        for target in self.selection_targets:
            matches = cmds.ls(target, long=True, flatten=True) or []
            if not matches and cmds.objExists(target):
                matches = [target]
            candidates.extend(matches)

        candidates = list(dict.fromkeys(candidates))
        if not candidates:
            print(f"[Detail.select] 対象が見つかりません: {self.selection_targets}")
            return False

        try:
            cmds.select(candidates, replace=True)
            try:
                cmds.viewFit(all=False)
            except Exception:
                pass
            return True
        except Exception as error:
            print(f"[Detail.select] 選択に失敗しました: {error}")
            return False

    def fix(self) -> None:
        """登録済みの自動修正処理を実行する."""
        if not self.can_fix:
            raise NotImplementedError("この項目には自動修正処理がありません。")
        self.fixer()


class ValidationBase(ABC):
    """バリデーション処理の共通インターフェース."""

    name: str = ""
    tooltip: str = ""
    order: int = 100
    tags: tuple[str, ...] = ()

    @abstractmethod
    def execute(self) -> ValidationResult:
        """バリデーションを実行して結果を返す."""
        ...


class CheckFile(ValidationBase):
    """チェックファイルモジュールを ValidationBase として扱うアダプター."""

    def __init__(self, module: Any) -> None:
        self.module_name = getattr(module, "__name__", repr(module))

        name = getattr(module, "name", None)
        if not isinstance(name, str) or not name.strip():
            raise TypeError(f"{self.module_name}: name は空でない str が必要です。")

        tooltip = getattr(module, "tooltip", "")
        if tooltip is None:
            tooltip = ""
        if not isinstance(tooltip, str):
            raise TypeError(f"{self.module_name}: tooltip は str が必要です。")

        order = getattr(module, "order", 100)
        if not isinstance(order, int):
            raise TypeError(f"{self.module_name}: order は int が必要です。")

        tags = getattr(module, "tags", ())
        if isinstance(tags, str):
            tags = (tags,)
        elif isinstance(tags, Sequence):
            tags = tuple(tags)
        else:
            raise TypeError(f"{self.module_name}: tags は文字列の Sequence が必要です。")
        if not all(isinstance(tag, str) for tag in tags):
            raise TypeError(f"{self.module_name}: tags の要素はすべて str が必要です。")

        execute = getattr(module, "execute", None)
        if not callable(execute):
            raise TypeError(f"{self.module_name}: execute は呼び出し可能である必要があります。")

        self.name = name.strip()
        self.tooltip = tooltip.strip()
        self.order = order
        self.tags = tuple(tag.strip() for tag in tags if tag.strip())
        self._execute = execute

    def execute(self) -> ValidationResult:
        """モジュールの execute() を実行し、戻り値の契約を検証する."""
        result = self._execute()
        if not isinstance(result, ValidationResult):
            raise TypeError(
                f"{self.module_name}.execute() は ValidationResult を返す必要があります。"
                f" 実際: {type(result).__name__}"
            )
        return result


class ValidatorLoadError(ValidationBase):
    """読み込みに失敗したバリデータを UI 上へ残す代替バリデータ."""

    order = 10_000
    tags = ("error", "load")

    def __init__(self, module_name: str, error: BaseException) -> None:
        self.module_name = module_name
        self.error_type = type(error).__name__
        self.error_message = str(error) or repr(error)
        short_name = module_name.rsplit(".", 1)[-1]
        self.name = f"読み込みエラー: {short_name}"
        self.tooltip = f"{module_name} の読み込みに失敗しました。"

    def execute(self) -> ValidationResult:
        """読み込みエラーの詳細を ERROR として返す."""
        return ValidationResult.error(
            "バリデータを読み込めませんでした。",
            [
                Detail(
                    issue=(
                        f"{self.module_name}: "
                        f"{self.error_type}: {self.error_message}"
                    ),
                    hint="Script Editor のトレースバックを確認してください。",
                )
            ],
        )
