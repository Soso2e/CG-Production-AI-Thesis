# -*- coding: utf-8 -*-
"""Source checks for the Local / DeepSeek provider integration."""

import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "scripts" / "provider_patch.py"
MAIN = ROOT / "scripts" / "main.py"


class ProviderPatchSourceTests(unittest.TestCase):
    def test_provider_patch_is_valid_python(self):
        ast.parse(PATCH.read_text(encoding="utf-8"))

    def test_provider_switch_and_current_deepseek_model_exist(self):
        source = PATCH.read_text(encoding="utf-8")
        self.assertIn('LOCAL_PROVIDER = "local"', source)
        self.assertIn('DEEPSEEK_PROVIDER = "deepseek"', source)
        self.assertIn('DEEPSEEK_MODEL = "deepseek-flash"', source)
        self.assertIn('DEEPSEEK_HOST = "api.deepseek.com"', source)
        self.assertNotIn('DEEPSEEK_MODEL = "deepseek-chat"', source)

    def test_api_key_is_session_only_or_environment_backed(self):
        source = PATCH.read_text(encoding="utf-8")
        self.assertIn('os.environ.get("DEEPSEEK_API_KEY"', source)
        self.assertIn("APIキーはMayaの設定へ保存しません", source)
        self.assertNotIn('stringValue=("DEEPSEEK_API_KEY"', source)

    def test_model_refresh_passes_api_token(self):
        source = PATCH.read_text(encoding="utf-8")
        self.assertIn('api_token=settings["api_token"]', source)

    def test_entry_point_installs_provider_patch(self):
        source = MAIN.read_text(encoding="utf-8")
        self.assertIn("from . import provider_patch", source)
        self.assertIn("provider_patch.install(qt_ui)", source)


if __name__ == "__main__":
    unittest.main()
