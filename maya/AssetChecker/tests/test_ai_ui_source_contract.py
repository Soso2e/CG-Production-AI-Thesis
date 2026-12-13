from __future__ import annotations

import unittest
from pathlib import Path


SCRIPTS_ROOT = Path(__file__).resolve().parents[1] / "scripts"


class AIUISourceContractTests(unittest.TestCase):
    def test_window_appends_fixed_tabs(self):
        source = (SCRIPTS_ROOT / "ui" / "window.py").read_text(encoding="utf-8")
        self.assertIn('addTab(self.library_tab, "保存したチェック")', source)
        self.assertIn('addTab(self.builder_tab, "チェック項目を作成")', source)
        self.assertIn('addTab(self.settings_tab, "AI設定")', source)

    def test_assetchecker_uses_maya_owned_tool_window(self):
        source = (SCRIPTS_ROOT / "ui" / "window.py").read_text(encoding="utf-8")
        self.assertIn("parent or Window._get_maya_main_window()", source)
        self.assertIn("setWindowFlag(QtCore.Qt.Tool, True)", source)
        self.assertNotIn("WindowStaysOnTopHint", source)

    def test_launcher_activates_window_without_global_topmost(self):
        source = (SCRIPTS_ROOT / "framework" / "launcher.py").read_text(encoding="utf-8")
        self.assertIn("window.show()", source)
        self.assertIn("window.raise_()", source)
        self.assertIn("window.activateWindow()", source)
        self.assertNotIn("WindowStaysOnTopHint", source)

    def test_http_work_is_threaded(self):
        source = (SCRIPTS_ROOT / "ui" / "async_task.py").read_text(encoding="utf-8")
        self.assertIn("QThread", source)
        self.assertNotIn("maya.cmds", source)

    def test_no_dynamic_code_execution(self):
        sources = "\n".join(
            path.read_text(encoding="utf-8")
            for folder in ("ai", "custom_validation")
            for path in (SCRIPTS_ROOT / folder).glob("*.py")
        )
        forbidden = ["eval" + "(", "exec" + "(", "subprocess", "os.system"]
        for token in forbidden:
            self.assertNotIn(token, sources)


if __name__ == "__main__":
    unittest.main()
