# -*- coding: utf-8 -*-
"""AI director (module D): AI path, clamping, fallbacks. Uses duck-typed fake clients."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from ai.lm_studio_client import LMStudioError  # noqa: E402
from semantic import ai_director, presets  # noqa: E402

CH = presets.CHANNELS
LABELS = ["left_arm", "right_arm", "left_elbow", "right_knee", "head"]
STATS = [
    {"category": "arm", "faces": 100, "labels": ["left_arm", "right_arm"]},
    {"category": "head", "faces": 50, "labels": ["head"]},
]


def settings(**extra):
    base = {"evaluation_mode": "ai_assisted", "base_url": "http://127.0.0.1:1234/v1"}
    base.update(extra)
    return base


class FakeClient(object):
    def __init__(self, answer, models=("qwen/qwen3-8b", "qwen/qwen3-vl-8b")):
        self.answer = answer
        self.models = list(models)
        self.calls = []

    def list_models(self):
        return list(self.models)

    def chat_json(self, model, messages, schema_name, schema, temperature=0.1, max_tokens=1200):
        self.calls.append({"model": model, "messages": messages, "schema_name": schema_name, "schema": schema})
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class OfflineClient(FakeClient):
    def list_models(self):
        raise LMStudioError("offline")


class PlanPolicyTests(unittest.TestCase):
    def test_ai_success_and_clamp(self):
        row = {c: 1.2 for c in CH}
        row["silhouette_importance"] = 9.0  # clamped to 1.5
        answer = {
            "multipliers": {"arm": row, "head": {c: 0.1 for c in CH}, "ghost": row},  # ghost dropped
            "channel_mix": {c: 0.5 for c in CH},
            "notes": "ok",
        }
        answer["channel_mix"]["texture_importance"] = -3
        client = FakeClient(answer)
        out = ai_director.plan_policy("hero close up", "dialogue_character", STATS, settings(), client)
        self.assertEqual(out["mode"], "ai")
        self.assertEqual(out["model"], "qwen/qwen3-8b")
        self.assertNotIn("ghost", out["multipliers"])
        self.assertEqual(out["multipliers"]["arm"]["silhouette_importance"], 1.5)
        self.assertEqual(out["multipliers"]["head"]["semantic_importance"], 0.5)
        self.assertEqual(out["channel_mix"]["texture_importance"], 0.0)
        schema = client.calls[0]["schema"]
        self.assertEqual(set(schema["properties"]["multipliers"]["properties"]), {"arm", "head"})
        system = client.calls[0]["messages"][0]["content"]
        self.assertIn("NOT output per-face", system)

    def test_garbage_falls_back(self):
        client = FakeClient({"multipliers": "nope", "channel_mix": [1, 2]})
        out = ai_director.plan_policy("x", "third_person_character", STATS, settings(), client)
        self.assertEqual(out["mode"], "fallback")
        self.assertTrue(out["reason"])
        for cat in ("arm", "head"):
            for ch in CH:
                self.assertTrue(0.5 <= out["multipliers"][cat][ch] <= 1.5)
        for ch in CH:
            self.assertTrue(0.0 <= out["channel_mix"][ch] <= 1.0)

    def test_connection_error_and_rule_based(self):
        out = ai_director.plan_policy("x", "custom", STATS, settings(), OfflineClient({}))
        self.assertEqual(out["mode"], "fallback")
        self.assertIn("接続", out["reason"])
        client = FakeClient({})
        out = ai_director.plan_policy("x", "custom", STATS, {"evaluation_mode": "rule_based"}, client)
        self.assertEqual(out["mode"], "fallback")
        self.assertEqual(client.calls, [])
        self.assertEqual(out["multipliers"]["arm"]["semantic_importance"], 1.0)  # custom 0.5 -> x1.0

    def test_fallback_uses_preset_keywords(self):
        out = ai_director.plan_policy("", "third_person_character", STATS, {}, None)
        self.assertEqual(out["mode"], "fallback")
        # "arm" keyword gives deformation 0.90 -> 1.4
        self.assertAlmostEqual(out["multipliers"]["arm"]["deformation_importance"], 1.4, places=3)

    def test_bad_settings_do_not_raise(self):
        out = ai_director.plan_policy("x", "custom", STATS, {"evaluation_mode": "bogus"}, FakeClient({}))
        self.assertEqual(out["mode"], "fallback")


class UserDeltaTests(unittest.TestCase):
    SUMMARY = [{"label": "left_arm", "category": "arm", "side": "left", "channel": "silhouette_importance",
                "mean_delta": 0.3, "faces": 40}]

    def test_ai_success_clamps_and_drops(self):
        answer = {"suggestions": [
            {"target_label": "right_arm", "channel": "silhouette_importance", "delta": 2.0, "reason": "mirror"},
            {"target_label": "nonexistent", "channel": "silhouette_importance", "delta": 0.2, "reason": "x"},
            {"target_label": "head", "channel": "bogus_channel", "delta": 0.2, "reason": "x"},
            {"target_label": "head", "channel": "semantic_importance", "delta": "abc", "reason": "x"},
            {"target_label": "head", "channel": "semantic_importance", "delta": 0.001, "reason": "tiny"},
            "garbage",
        ]}
        client = FakeClient(answer)
        out = ai_director.propose_from_user_deltas(self.SUMMARY, LABELS, "hero", settings(), client)
        self.assertEqual(out["mode"], "ai")
        self.assertEqual(len(out["suggestions"]), 1)
        s = out["suggestions"][0]
        self.assertEqual((s["target_label"], s["channel"], s["delta"], s["source"]),
                         ("right_arm", "silhouette_importance", 0.5, "ai"))
        self.assertEqual(s["id"], ai_director.suggestion_id("right_arm", "silhouette_importance"))
        enum = client.calls[0]["schema"]["properties"]["suggestions"]["items"]["properties"]["target_label"]["enum"]
        self.assertEqual(enum, LABELS)

    def test_missing_suggestions_key_falls_back(self):
        out = ai_director.propose_from_user_deltas(self.SUMMARY, LABELS, "", settings(), FakeClient({"foo": 1}))
        self.assertEqual(out["mode"], "fallback")
        self.assertEqual(out["suggestions"][0]["target_label"], "right_arm")

    def test_mirror_fallback_on_connection_error(self):
        out = ai_director.propose_from_user_deltas(self.SUMMARY, LABELS, "", settings(), OfflineClient({}))
        self.assertEqual(out["mode"], "fallback")
        self.assertEqual(len(out["suggestions"]), 1)
        s = out["suggestions"][0]
        self.assertEqual(s["target_label"], "right_arm")
        self.assertEqual(s["source"], "rule")
        self.assertAlmostEqual(s["delta"], 0.21, places=4)

    def test_rule_based_never_calls_client_and_joint_fallback(self):
        client = FakeClient({})
        summary = [{"label": "left_elbow", "category": "arm", "side": "left", "channel": "deformation_importance",
                    "mean_delta": -0.2, "faces": 10}]
        out = ai_director.propose_from_user_deltas(summary, LABELS, "", {"evaluation_mode": "rule_based"}, client)
        self.assertEqual(client.calls, [])
        targets = {s["target_label"]: s for s in out["suggestions"]}
        self.assertEqual(set(targets), {"right_knee"})  # no right_elbow label; knee is a joint
        self.assertAlmostEqual(targets["right_knee"]["delta"], -0.14, places=4)
        # joint spreading is deformation-only
        summary[0]["channel"] = "silhouette_importance"
        out = ai_director.propose_from_user_deltas(summary, LABELS, "", {}, None)
        self.assertEqual(out["suggestions"], [])


class CritiqueTests(unittest.TestCase):
    FEEDBACK = {
        "stats": [
            {"label": "left_arm", "category": "arm", "side": "left", "mean": 0.020, "p95": 0.05, "faces": 80},
            {"label": "left_elbow", "category": "arm", "side": "left", "mean": 0.018, "p95": 0.04, "faces": 20},
            {"label": "head", "category": "head", "side": "center", "mean": 0.002, "p95": 0.004, "faces": 60},
        ],
        "summary": {"mean": 0.01},
    }

    def test_fallback_raises_silhouette_and_deformation(self):
        out = ai_director.critique_lod(self.FEEDBACK, None, "", {"evaluation_mode": "rule_based"}, None)
        self.assertEqual(out["mode"], "fallback")
        by_label = {s["target_label"]: s for s in out["suggestions"]}
        self.assertEqual(set(by_label), {"left_arm", "left_elbow"})
        self.assertEqual(by_label["left_arm"]["channel"], "silhouette_importance")
        self.assertEqual(by_label["left_elbow"]["channel"], "deformation_importance")
        for s in by_label.values():
            self.assertTrue(0 < s["delta"] <= 0.5)
            self.assertEqual(s["source"], "rule")
        self.assertEqual({i["label"] for i in out["issues"]}, {"left_arm", "left_elbow"})

    def test_ai_llm_path_without_images(self):
        answer = {"suggestions": [{"target_label": "head", "channel": "silhouette_importance", "delta": -0.9,
                                   "reason": "waste"}],
                  "issues": [{"label": "head", "problem": "x"}, {"label": "zzz", "problem": "dropped"}]}
        client = FakeClient(answer)
        out = ai_director.critique_lod(self.FEEDBACK, None, "far camera", settings(), client)
        self.assertEqual(out["mode"], "ai")
        self.assertEqual(client.calls[0]["model"], "qwen/qwen3-8b")
        self.assertIsInstance(client.calls[0]["messages"][1]["content"], str)
        self.assertEqual(out["suggestions"][0]["delta"], -0.5)
        self.assertEqual(out["issues"], [{"label": "head", "problem": "x"}])

    def test_vision_path_includes_image_url(self):
        client = FakeClient({"suggestions": [], "issues": []})
        out = ai_director.critique_lod(self.FEEDBACK, [b"\x89PNGfake"], "", settings(), client)
        self.assertEqual(out["mode"], "ai")
        self.assertEqual(client.calls[0]["model"], "qwen/qwen3-vl-8b")
        content = client.calls[0]["messages"][1]["content"]
        self.assertIsInstance(content, list)
        urls = [p["image_url"]["url"] for p in content if p.get("type") == "image_url"]
        self.assertEqual(len(urls), 1)
        self.assertTrue(urls[0].startswith("data:image/png;base64,"))
        # attempts log is redacted
        request = out["attempts"][0]["request"]
        self.assertEqual(request[1]["content"][1]["image_url"]["url"], "[image omitted]")

    def test_vision_failure_falls_back_to_llm(self):
        class Flaky(FakeClient):
            def chat_json(self, model, messages, schema_name, schema, temperature=0.1, max_tokens=1200):
                if "vl" in model:
                    raise LMStudioError("vision broke")
                return super().chat_json(model, messages, schema_name, schema, temperature, max_tokens)

        client = Flaky({"suggestions": [], "issues": []})
        out = ai_director.critique_lod(self.FEEDBACK, [b"x"], "", settings(), client)
        self.assertEqual(out["mode"], "ai")
        self.assertEqual(out["model"], "qwen/qwen3-8b")
        self.assertEqual([a["status"] for a in out["attempts"]], ["failed", "ok"])

    def test_connection_error_falls_back(self):
        out = ai_director.critique_lod(self.FEEDBACK, None, "", settings(), OfflineClient({}))
        self.assertEqual(out["mode"], "fallback")
        self.assertTrue(out["suggestions"])

    def test_explicit_models_survive_list_failure(self):
        client = OfflineClient({"suggestions": [], "issues": []})
        out = ai_director.critique_lod(self.FEEDBACK, None, "", settings(planner_model="my-llm"), client)
        self.assertEqual(out["mode"], "ai")
        self.assertEqual(out["model"], "my-llm")

    def test_empty_feedback(self):
        out = ai_director.critique_lod({}, None, "", settings(), FakeClient({}))
        self.assertEqual(out["mode"], "fallback")
        self.assertEqual(out["suggestions"], [])


if __name__ == "__main__":
    unittest.main()
