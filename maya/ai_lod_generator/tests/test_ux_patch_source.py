# -*- coding: utf-8 -*-
"""Source-level checks for the v0.9 workflow UX without importing Maya/PySide6."""

import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
UX_PATCH = ROOT / "scripts" / "ux_patch.py"
MAIN = ROOT / "scripts" / "main.py"


class UXPatchSourceTests(unittest.TestCase):
    def test_ux_patch_is_valid_python(self):
        source = UX_PATCH.read_text(encoding="utf-8")
        ast.parse(source)

    def test_workflow_exposes_guided_steps(self):
        source = UX_PATCH.read_text(encoding="utf-8")
        for text in (
            "Workflow",
            'STEP_NAMES = ("準備", "LOD設計", "生成・確認")',
            "workflow_state.approve()",
            "production_workflow.generate",
            "Advanced / Research",
            "workflow_mode_standard_button",
            "workflow_mode_ai_button",
            "workflow_ai_card",
        ):
            self.assertIn(text, source)

    def test_workflow_reuses_existing_actions(self):
        source = UX_PATCH.read_text(encoding="utf-8")
        self.assertIn("self.analyze_selection", source)
        self.assertIn("self.generate_semantic_map", source)
        self.assertIn("self.generate_lods", source)
        self.assertNotIn("polyReduce(", source)

    def test_tab_persistence_is_name_based(self):
        source = UX_PATCH.read_text(encoding="utf-8")
        self.assertIn("SelectedTab_v3", source)
        self.assertIn("self.tabs.tabText(index)", source)
        self.assertIn("_set_tab_by_text", source)

    def test_main_installs_ux_after_phase3(self):
        source = MAIN.read_text(encoding="utf-8")
        phase3 = source.index("phase3_patch.install(qt_ui)")
        ux = source.index("ux_patch.install(qt_ui)")
        self.assertLess(phase3, ux)


if __name__ == "__main__":
    unittest.main()
