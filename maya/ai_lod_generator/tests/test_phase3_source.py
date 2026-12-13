# -*- coding: utf-8 -*-
"""Source-level contracts for Semantic LOD Phase 3 without importing Maya/PySide6."""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
FILES = [
    SCRIPTS / "phase3_metrics.py",
    SCRIPTS / "phase3_ai.py",
    SCRIPTS / "phase3_export.py",
    SCRIPTS / "phase3_maya_metrics.py",
    SCRIPTS / "phase3_vlm.py",
    SCRIPTS / "phase3_runner.py",
    SCRIPTS / "phase3_patch.py",
]


class Phase3SourceTests(unittest.TestCase):
    def test_phase3_sources_are_valid_python(self):
        for path in FILES:
            ast.parse(path.read_text(encoding="utf-8"))

    def test_runner_has_three_default_scenarios_and_bounded_retry(self):
        source = (SCRIPTS / "phase3_runner.py").read_text(encoding="utf-8")
        for preset in (
            "third_person_character",
            "dialogue_character",
            "crowd_character",
        ):
            self.assertIn(preset, source)
        self.assertIn("min(2", source)
        self.assertIn('reducer_mode = "compare_all" if attempt_index == 0 else "semantic_qem"', source)
        self.assertIn("phase3_vlm.review_candidate", source)
        self.assertIn("public_ai_settings", source)

    def test_metrics_cover_issue_36_dimensions(self):
        source = (SCRIPTS / "phase3_metrics.py").read_text(encoding="utf-8")
        for metric in (
            "chamfer_distance",
            "hausdorff_distance",
            "silhouette_difference",
            "normal_difference",
            "uv_seam_error",
            "material_boundary_error",
            "skin_deformation_error",
            "popping_error",
        ):
            self.assertIn(metric, source)
        maya_source = (SCRIPTS / "phase3_maya_metrics.py").read_text(encoding="utf-8")
        self.assertIn("getUVIndex", maya_source)
        self.assertIn('("side", "rightSide")', maya_source)

    def test_ai_actions_are_schema_limited(self):
        source = (SCRIPTS / "phase3_ai.py").read_text(encoding="utf-8")
        for action in (
            "accept",
            "modify_importance",
            "modify_weights",
            "retry_within_limits",
        ):
            self.assertIn(action, source)
        self.assertIn('"minimum": -0.08', source)
        self.assertIn('"maximum": 0.08', source)
        self.assertIn('projection["vertex_values"]', source)
        self.assertIn('projection["edge_values"]', source)

    def test_vlm_review_uses_structured_schema_and_four_views(self):
        source = (SCRIPTS / "phase3_vlm.py").read_text(encoding="utf-8")
        self.assertIn('"acceptable"', source)
        self.assertIn('"quality_score"', source)
        self.assertIn('("current", "front", "side", "top")', source)
        self.assertIn("image_data_url", source)

    def test_ui_exposes_experiment_export_and_human_rating(self):
        source = (SCRIPTS / "phase3_patch.py").read_text(encoding="utf-8")
        self.assertIn('self.tabs.addTab(self._build_phase3_tab(), "Phase 3")', source)
        self.assertIn("phase3_export.save_csv", source)
        self.assertIn("phase3_export.save_json", source)
        self.assertIn("add_human_evaluation", source)
        self.assertIn('qt_ui.TOOL_VERSION = "0.8.0"', source)

    def test_entry_point_installs_phase3_last(self):
        source = (SCRIPTS / "main.py").read_text(encoding="utf-8")
        runtime = source.index("phase2_runtime.install(qt_ui)")
        phase3 = source.index("phase3_patch.install(qt_ui)")
        self.assertLess(runtime, phase3)


if __name__ == "__main__":
    unittest.main()
