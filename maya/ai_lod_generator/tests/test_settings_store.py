# -*- coding: utf-8 -*-
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import settings_store  # noqa: E402


class FakeCmds(object):
    def __init__(self):
        self.values = {}

    def optionVar(self, **kwargs):
        if "exists" in kwargs:
            return kwargs["exists"] in self.values
        if "query" in kwargs:
            return self.values.get(kwargs["query"])
        if "stringValue" in kwargs:
            key, value = kwargs["stringValue"]
            self.values[key] = value
            return None
        if "remove" in kwargs:
            self.values.pop(kwargs["remove"], None)
            return None
        raise AssertionError("Unsupported optionVar call: {0}".format(kwargs))


class SettingsStoreTests(unittest.TestCase):
    def test_build_and_split_endpoint(self):
        url = settings_store.build_base_url("http", "127.0.0.1", 1234, "v1")
        self.assertEqual(url, "http://127.0.0.1:1234/v1")
        parts = settings_store.split_base_url(url)
        self.assertEqual(parts["host"], "127.0.0.1")
        self.assertEqual(parts["port"], 1234)
        self.assertEqual(parts["api_path"], "/v1")

    def test_migrates_legacy_base_url(self):
        values = settings_store.normalize_persistent_settings(
            {"base_url": "https://example.local:4444/openai/v1"}
        )
        self.assertEqual(values["protocol"], "https")
        self.assertEqual(values["host"], "example.local")
        self.assertEqual(values["port"], 4444)
        self.assertEqual(values["api_path"], "/openai/v1")

    def test_save_load_and_reset_option_var(self):
        cmds = FakeCmds()
        saved = settings_store.save_settings(
            cmds,
            {
                "evaluation_mode": "ai_assisted",
                "protocol": "http",
                "host": "localhost",
                "port": 1234,
                "api_path": "/v1",
                "planner_model": "qwen-text",
                "vision_model": "qwen-vl",
                "api_token": "must-not-persist",
            },
        )
        self.assertNotIn("api_token", saved)
        raw = cmds.values[settings_store.SETTINGS_OPTION_VAR]
        self.assertNotIn("must-not-persist", raw)
        self.assertEqual(json.loads(raw)["planner_model"], "qwen-text")
        loaded = settings_store.load_settings(cmds)
        self.assertEqual(loaded["vision_model"], "qwen-vl")
        defaults = settings_store.reset_settings(cmds)
        self.assertFalse(cmds.optionVar(exists=settings_store.SETTINGS_OPTION_VAR))
        self.assertEqual(defaults["host"], "127.0.0.1")

    def test_invalid_port_falls_back_to_defaults(self):
        values = settings_store.normalize_persistent_settings(
            {"host": "localhost", "port": "not-a-port"}
        )
        self.assertEqual(values["port"], 1234)


if __name__ == "__main__":
    unittest.main()
