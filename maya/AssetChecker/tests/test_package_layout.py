from __future__ import annotations

import ast
import json
import unittest
from pathlib import Path


TOOL_ROOT = Path(__file__).resolve().parents[1]


class PackageLayoutTests(unittest.TestCase):
    def test_configured_scripts_directory_exists(self) -> None:
        info = json.loads((TOOL_ROOT / "tool_info.json").read_text(encoding="utf-8"))

        scripts_dir = info.get("scripts_dir", "scripts")

        self.assertEqual(scripts_dir, "scripts")
        self.assertTrue((TOOL_ROOT / scripts_dir / "__init__.py").is_file())

    def test_standard_sonatools_directories_exist(self) -> None:
        for relative in ("scripts", "shelves", "tests", "Document"):
            self.assertTrue((TOOL_ROOT / relative).is_dir(), relative)

    def test_master_installer_does_not_skip_asset_checker(self) -> None:
        install_source = (TOOL_ROOT.parent / "install.py").read_text(encoding="utf-8")
        module = ast.parse(install_source)
        skip_dirs = None
        for node in module.body:
            if not isinstance(node, ast.Assign):
                continue
            if any(isinstance(target, ast.Name) and target.id == "_SKIP_DIRS" for target in node.targets):
                skip_dirs = ast.literal_eval(node.value)
                break

        self.assertIsNotNone(skip_dirs)
        self.assertNotIn("AssetChecker", skip_dirs)
        self.assertNotIn("AssetChecker_vS", skip_dirs)

    def test_top_level_directories_do_not_collide_on_windows(self) -> None:
        names = [path.name.casefold() for path in TOOL_ROOT.iterdir() if path.is_dir()]

        self.assertEqual(len(names), len(set(names)))


if __name__ == "__main__":
    unittest.main()
