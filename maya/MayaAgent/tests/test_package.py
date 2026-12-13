import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _installer_core.installer import _info, _copy_and_validate
from _installer_core.module_writer import write_module


class PackageTests(unittest.TestCase):
    def test_standard_installed_package_import(self):
        source = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            modules = Path(tmp)
            target = modules / "MayaAgent"
            info = _info(source)
            _copy_and_validate(source, target, info)
            mod = write_module(modules, info["name"], info["version"], target)
            self.assertTrue((target / "engine.py").is_file())
            self.assertTrue((target / "Document").is_dir())
            self.assertTrue(
                (target / "skills" / "asset_checker" / "skill.json").is_file()
            )
            skill = json.loads((target / "skills" / "asset_checker" / "skill.json").read_text(encoding="utf-8"))
            self.assertEqual(skill["capabilities"], ["asset.validate"])
            spec = importlib.util.spec_from_file_location(
                "agent_installed",
                target / "__init__.py",
                submodule_search_locations=[str(target)],
            )
            package = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(package)
            self.assertTrue(callable(package.run))
            self.assertIn("PYTHONPATH +:= ..", mod.read_text())
