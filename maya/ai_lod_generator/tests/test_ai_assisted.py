# -*- coding: utf-8 -*-
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from ai import config, schemas, selector  # noqa: E402
from ai.lm_studio_client import (  # noqa: E402
    LMStudioError,
    choose_models,
    parse_json_content,
)

CANDIDATES = [
    {"label": "conservative", "status": "ok", "metrics": {"score": 88, "target_error": 0.08, "candidate_triangles": 580}},
    {"label": "target", "status": "ok", "metrics": {"score": 92, "target_error": 0.01, "candidate_triangles": 500}},
    {"label": "aggressive", "status": "ok", "metrics": {"score": 70, "target_error": 0.09, "candidate_triangles": 410}},
]


class FakeClient(object):
    def list_models(self):
        return ["qwen/qwen3-8b", "qwen/qwen3-vl-8b"]

    def chat_json(self, model, messages, schema_name, schema, temperature=0.1, max_tokens=1200):
        if schema_name == "lod_visual_review":
            return {
                "best_candidate": "conservative",
                "source_notes": "thin antenna",
                "reviews": [
                    {
                        "candidate": item["label"],
                        "visual_score": 90 if item["label"] == "conservative" else 70,
                        "silhouette_score": 90,
                        "artifact_risk": 10,
                        "reason": "ok",
                    }
                    for item in CANDIDATES
                ],
            }
        return {
            "selected_candidate": "conservative",
            "confidence": 0.82,
            "reason": "visual silhouette is safer",
            "retry": False,
            "retry_remaining_ratios": [],
            "preserve_overrides": {},
            "risk_flags": ["thin_feature"],
        }


class FailingClient(FakeClient):
    def list_models(self):
        raise LMStudioError("offline")


class AIAssistedTests(unittest.TestCase):
    def test_adds_v1_to_bare_endpoint(self):
        self.assertEqual(config.normalize_base_url("127.0.0.1:1234"), "http://127.0.0.1:1234/v1")

    def test_rejects_remote_endpoint_without_permission(self):
        with self.assertRaises(ValueError):
            config.normalize_ai_settings({
                "evaluation_mode": "ai_assisted",
                "base_url": "http://192.168.1.2:1234/v1",
                "allow_remote_endpoint": False,
            })

    def test_public_settings_remove_token(self):
        public = config.public_ai_settings({"evaluation_mode": "rule_based", "api_token": "secret"})
        self.assertNotIn("api_token", public)

    def test_parses_fenced_json(self):
        self.assertEqual(parse_json_content('```json\n{"ok": true}\n```'), {"ok": True})

    def test_prefers_qwen_text_and_vl_models(self):
        chosen = choose_models(["qwen/qwen3-vl-8b", "qwen/qwen3-8b", "other/model"])
        self.assertEqual(chosen["planner_model"], "qwen/qwen3-8b")
        self.assertEqual(chosen["vision_model"], "qwen/qwen3-vl-8b")

    def test_validates_constrained_retry(self):
        decision = schemas.validate_planner_decision(
            {
                "selected_candidate": "target",
                "confidence": 0.8,
                "reason": "balanced",
                "retry": True,
                "retry_remaining_ratios": [0.28, 0.30],
                "preserve_overrides": {"hard_edge": True},
                "risk_flags": [],
            },
            ["conservative", "target", "aggressive"],
            target_ratio=0.25,
            allow_retry=True,
        )
        self.assertTrue(decision["retry"])
        self.assertEqual(decision["retry_remaining_ratios"], [0.28, 0.3])

    def test_rejects_unknown_candidate(self):
        with self.assertRaises(ValueError):
            schemas.validate_planner_decision(
                {
                    "selected_candidate": "invented",
                    "confidence": 0.8,
                    "reason": "",
                    "retry": False,
                    "retry_remaining_ratios": [],
                    "preserve_overrides": {},
                    "risk_flags": [],
                },
                ["target"],
                target_ratio=0.25,
                allow_retry=False,
            )

    def test_rejects_retry_too_far_from_target(self):
        with self.assertRaises(ValueError):
            schemas.validate_planner_decision(
                {
                    "selected_candidate": "target",
                    "confidence": 0.8,
                    "reason": "",
                    "retry": True,
                    "retry_remaining_ratios": [0.8],
                    "preserve_overrides": {},
                    "risk_flags": [],
                },
                ["target"],
                target_ratio=0.25,
                allow_retry=True,
            )

    def test_ai_can_override_rule_choice(self):
        result = selector.select_candidate(
            source_stats={"triangles": 1000},
            level=1,
            target_ratio=0.5,
            candidates=CANDIDATES,
            ai_settings={
                "evaluation_mode": "ai_assisted",
                "base_url": "http://127.0.0.1:1234/v1",
                "use_vlm": True,
            },
            preview_paths={"source": __file__, "conservative": __file__},
            client=FakeClient(),
        )
        self.assertEqual(result["selected_candidate"], "conservative")
        self.assertEqual(result["mode"], "ai_assisted")

    def test_offline_server_falls_back_to_rule(self):
        result = selector.select_candidate(
            source_stats={"triangles": 1000},
            level=1,
            target_ratio=0.5,
            candidates=CANDIDATES,
            ai_settings={
                "evaluation_mode": "ai_assisted",
                "base_url": "http://127.0.0.1:1234/v1",
            },
            client=FailingClient(),
        )
        self.assertEqual(result["selected_candidate"], "target")
        self.assertTrue(result["fallback_used"])


if __name__ == "__main__":
    unittest.main()
