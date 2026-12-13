# -*- coding: utf-8 -*-
"""Maya Asset Validator の起動モジュール.

validator_library/ を動的スキャンしてタブとチェック項目を自動生成します。

Example:
    Maya Script Editor から::

        import framework.launcher as launcher
        launcher.create_tool()

Attributes:
    window (Window | None): 現在表示中の UI ウィンドウインスタンス。再利用時に閉じられる。
"""

from __future__ import annotations
from ui.window import Window
from framework.loader import scan


window: Window | None = None


def create_tool() -> Window:
    """Asset Validator ツールを作成・表示する.

    validator_library/ を動的スキャンしてタブとチェック項目を自動生成します。
    既存の `Window` があれば安全に閉じてから新規に作成します。

    Returns:
        Window: 作成・表示された UI ウィンドウインスタンス。
    """
    global window

    if window is not None:
        try:
            window.close()
            window.deleteLater()
        except Exception:
            pass

    window = Window(scan())
    # MayaQWidgetDockableMixin が使える場合は dockable=True でワークスペースコントロールとして表示。
    # ミックスインがない場合は通常の show() にフォールバック。
    try:
        window.show(dockable=True)
    except TypeError:
        window.show()

    window.raise_()
    window.activateWindow()
    return window
