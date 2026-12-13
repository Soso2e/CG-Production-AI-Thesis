import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch
from test_requirements import RUNTIME

path = Path(__file__).resolve().parents[1] / "dev" / "evaluate_requirements.py"
loader = importlib.util.spec_from_file_location("requirement_evaluation", path)
evaluation = importlib.util.module_from_spec(loader)
loader.loader.exec_module(evaluation)


class EvaluationTests(unittest.TestCase):
    def test_mock_mode_is_explicit_and_unmeasured_fields_are_null(self):
        with patch("ai.client.OpenAICompatibleClient._request_json", side_effect=AssertionError("No network")):
            for case in evaluation.CASES:
                row = evaluation.evaluate(RUNTIME, case, "mock")
                self.assertEqual(row["mode"], "mock")
                self.assertTrue(row["expected_status_met"], row)
                self.assertEqual(row["error"], "")
                self.assertIsNone(row["tests_passed"])
                self.assertIsNone(row["question_appropriateness"])
                self.assertEqual(row["ai_attempts"], 0)

    def test_live_connection_failure_never_becomes_success(self):
        with patch("ai.client.OpenAICompatibleClient._request_json", side_effect=RuntimeError("Offline")):
            row = evaluation.evaluate(RUNTIME, evaluation.CASES[0], "live")
        self.assertEqual(row["mode"], "live")
        self.assertFalse(row["requirement_ready"])
        self.assertFalse(row["json_schema_success"])
        self.assertIn("Offline", row["error"])
