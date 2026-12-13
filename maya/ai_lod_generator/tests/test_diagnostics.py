# -*- coding: utf-8 -*-
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import diagnostics  # noqa: E402


class FakeClient(object):
    def __init__(self, base_url, timeout_seconds=90.0, api_token=""):
        self.base_url = base_url

    def list_models(self):
        return ["qwen3-8b", "qwen3-vl-8b"]

    def chat_json(self, model, messages, schema_name, schema, **kwargs):
        return {"ok": True, "message": "{0} ok".format(model)}


class FailingClient(FakeClient):
    def list_models(self):
        raise RuntimeError("offline")


class DiagnosticsTests(unittest.TestCase):
    def settings(self):
        return {
            "evaluation_mode": "ai_assisted",
            "base_url": "http://127.0.0.1:1234/v1",
            "planner_model": "",
            "vision_model": "",
            "use_vlm": True,
            "max_retry_rounds": 1,
            "allow_remote_endpoint": False,
        }

    def test_connection_llm_and_vlm_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "test.png"
            image.write_bytes(b"not-a-real-png-but-readable-by-data-url")
            report = diagnostics.diagnose_lm_studio(
                self.settings(),
                image_path=str(image),
                client_factory=FakeClient,
            )
        self.assertTrue(report["ok"])
        statuses = {item["name"]: item["status"] for item in report["stages"]}
        self.assertEqual(statuses["connection"], "pass")
        self.assertEqual(statuses["llm"], "pass")
        self.assertEqual(statuses["vlm"], "pass")

    def test_vlm_is_skipped_without_image(self):
        report = diagnostics.diagnose_lm_studio(
            self.settings(),
            image_path=None,
            client_factory=FakeClient,
        )
        statuses = {item["name"]: item["status"] for item in report["stages"]}
        self.assertEqual(statuses["vlm"], "skipped")
        self.assertTrue(report["ok"])

    def test_connection_failure_stops_without_explicit_model(self):
        report = diagnostics.diagnose_lm_studio(
            self.settings(),
            client_factory=FailingClient,
        )
        self.assertFalse(report["ok"])
        self.assertEqual(report["stages"][0]["name"], "connection")
        self.assertEqual(report["stages"][0]["status"], "fail")

    def test_explicit_model_continues_when_models_endpoint_fails(self):
        settings = self.settings()
        settings["planner_model"] = "deepseek-chat"
        settings["use_vlm"] = False
        report = diagnostics.diagnose_lm_studio(
            settings,
            client_factory=FailingClient,
        )
        self.assertTrue(report["ok"])
        self.assertEqual(report["chosen_models"]["planner_model"], "deepseek-chat")

    def test_format_report_lines(self):
        lines = diagnostics.format_report_lines(
            {
                "ok": True,
                "stages": [
                    {"name": "connection", "status": "pass", "message": "ok"}
                ],
                "chosen_models": {
                    "planner_model": "qwen",
                    "vision_model": "qwen-vl",
                },
            }
        )
        self.assertIn("診断結果: PASS", lines[0])
        self.assertTrue(any("LLM=qwen" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
