# -*- coding: utf-8 -*-
"""Source checks for the Semantic QEM Phase 2 Maya integration."""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
FILES = [
    SCRIPTS / "reducers" / "qem_core.py",
    SCRIPTS / "reducers" / "maya_semantic_qem.py",
    SCRIPTS / "phase2_generator.py",
    SCRIPTS / "phase2_patch.py",
    SCRIPTS / "phase2_runtime.py",
]


class Phase2SourceTests(unittest.TestCase):
    def test_phase2_sources_are_valid_python(self):
        for path in FILES:
            ast.parse(path.read_text(encoding="utf-8"))

    def test_ui_exposes_all_reducer_modes(self):
        source = (SCRIPTS / "phase2_patch.py").read_text(encoding="utf-8")
        for mode in (
            "maya_poly_reduce",
            "standard_qem",
            "semantic_qem",
            "compare_all",
        ):
            self.assertIn(mode, source)
        self.assertIn('qt_ui.TOOL_VERSION = "0.7.0"', source)

    def test_generator_records_history_comparison_and_previews(self):
        source = (SCRIPTS / "phase2_generator.py").read_text(encoding="utf-8")
        self.assertIn('"collapse_history"', source)
        self.assertIn('"comparison"', source)
        self.assertIn("capture_previews", source)

    def test_runtime_requires_semantic_map_and_blocks_only_invalid_edge(self):
        source = (SCRIPTS / "phase2_runtime.py").read_text(encoding="utf-8")
        self.assertIn("重要度マップを生成してください", source)
        self.assertIn("self._blocked_edges.add(pair)", source)
        self.assertNotIn("self.versions[a] += 1", source)

    def test_entry_point_install_order(self):
        source = (SCRIPTS / "main.py").read_text(encoding="utf-8")
        provider = source.index("provider_patch.install(qt_ui)")
        phase2 = source.index("phase2_patch.install(qt_ui)")
        runtime = source.index("phase2_runtime.install(qt_ui)")
        self.assertLess(provider, phase2)
        self.assertLess(phase2, runtime)


if __name__ == "__main__":
    unittest.main()
