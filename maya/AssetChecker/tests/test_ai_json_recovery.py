from __future__ import annotations

import sys
import unittest
from pathlib import Path

SCRIPTS_ROOT = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_ROOT))

from ai.client import AIClientError, parse_json_content


class AIJsonRecoveryTests(unittest.TestCase):
    def test_accepts_plain_object(self):
        self.assertEqual(parse_json_content('{"status":"ok"}'), {"status": "ok"})

    def test_accepts_markdown_fenced_object(self):
        response = '```json\n{"status":"ok","value":1}\n```'
        self.assertEqual(parse_json_content(response)["value"], 1)

    def test_recovers_object_wrapped_in_prose(self):
        response = '修正版です。\n{"status":"ok","value":2}\n以上です。'
        self.assertEqual(parse_json_content(response)["value"], 2)

    def test_recovers_first_complete_object_when_provider_appends_second_object(self):
        response = (
            '{"status":"ok","definition":{"id":"first"}}\n'
            '{"status":"ok","definition":{"id":"second"}}'
        )
        parsed = parse_json_content(response)
        self.assertEqual(parsed["definition"]["id"], "first")

    def test_skips_invalid_brace_before_valid_object(self):
        response = '説明 {not json}\n{"status":"ok","value":3}'
        self.assertEqual(parse_json_content(response)["value"], 3)

    def test_rejects_top_level_array(self):
        with self.assertRaisesRegex(AIClientError, "JSON object"):
            parse_json_content('[{"status":"ok"}]')

    def test_rejects_text_without_object(self):
        with self.assertRaises(AIClientError):
            parse_json_content("hello")


if __name__ == "__main__":
    unittest.main()
