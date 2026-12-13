# -*- coding: utf-8 -*-
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from semantic import intent_planner, map_builder, presets, schema  # noqa: E402
from ai.lm_studio_client import LMStudioClient, LMStudioError  # noqa: E402


REGIONS = [
    {"id": "material:face_mat", "label": "face_mat", "source": "material", "face_indices": [0, 1], "metadata": {}},
    {"id": "material:body_mat", "label": "body_mat", "source": "material", "face_indices": [2, 3, 4, 5], "metadata": {}},
    {"id": "joint:elbow_l", "label": "elbow_l", "source": "skin_influence", "face_indices": [], "metadata": {}},
]


class FakeClient(object):
    def chat_json(self, model, messages, schema_name, schema, temperature=0.1, max_tokens=2200):
        return {
            "asset_type": "character",
            "camera_context": "close_up_dialogue",
            "gameplay_context": "facial_performance",
            "global_weights": {channel: 0.5 for channel in presets.CHANNELS},
            "priority_regions": [
                {
                    "region_id": "material:face_mat",
                    "weights": {
                        "semantic_importance": 1.0,
                        "silhouette_importance": 0.9,
                        "deformation_importance": 1.0,
                        "texture_importance": 1.0,
                        "gameplay_importance": 0.8,
                    },
                    "confidence": 0.9,
                    "reason": "dialogue close-up",
                }
            ],
            "maximum_loss_tolerance": 0.1,
            "required_test_poses": ["mouth_open"],
            "confidence": 0.9,
            "reasoning": "face is the primary visible region",
            "unresolved_region_ids": ["joint:elbow_l"],
        }


class FailingClient(object):
    def chat_json(self, *args, **kwargs):
        raise LMStudioError("offline")


class JsonObjectFallbackClient(LMStudioClient):
    def __init__(self):
        super(JsonObjectFallbackClient, self).__init__("http://127.0.0.1:1234/v1")
        self.formats = []

    def _request_json(self, method, path, payload=None):
        self.formats.append(payload["response_format"]["type"])
        if len(self.formats) == 1:
            raise LMStudioError("AI endpoint HTTP 400: json_schema unsupported")
        return {"choices": [{"message": {"content": '{"ok": true}'}}]}


class SemanticPhase1Tests(unittest.TestCase):
    def test_json_schema_falls_back_to_json_object(self):
        client = JsonObjectFallbackClient()
        result = client.chat_json(
            model="deepseek-v4-flash",
            messages=[{"role": "user", "content": "Return JSON"}],
            schema_name="test",
            schema={"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]},
        )
        self.assertEqual(result, {"ok": True})
        self.assertEqual(client.formats, ["json_schema", "json_object"])

    def test_schema_rejects_unknown_region(self):
        payload = {
            "asset_type": "character",
            "camera_context": "test",
            "gameplay_context": "test",
            "global_weights": {channel: 0.5 for channel in presets.CHANNELS},
            "priority_regions": [{
                "region_id": "invented:face",
                "weights": {channel: 0.5 for channel in presets.CHANNELS},
                "confidence": 0.5,
                "reason": "guess",
            }],
            "maximum_loss_tolerance": 0.2,
            "required_test_poses": [],
            "confidence": 0.5,
            "reasoning": "",
            "unresolved_region_ids": [],
        }
        with self.assertRaises(ValueError):
            schema.validate_production_intent(payload, [item["id"] for item in REGIONS])

    def test_different_presets_create_different_maps(self):
        dialogue = presets.build_fallback_plan("dialogue_character", "", REGIONS)
        crowd = presets.build_fallback_plan("crowd_character", "", REGIONS)
        dialogue_map = map_builder.build_face_map(6, REGIONS, dialogue)
        crowd_map = map_builder.build_face_map(6, REGIONS, crowd)
        self.assertGreater(
            dialogue_map["channels"]["semantic_importance"][0],
            crowd_map["channels"]["semantic_importance"][0],
        )

    def test_manual_override_changes_only_selected_faces(self):
        plan = presets.build_fallback_plan("dialogue_character", "", REGIONS)
        original = map_builder.build_face_map(6, REGIONS, plan)
        changed = map_builder.apply_face_override(original, "gameplay_importance", [3, 4], 0.99)
        self.assertEqual(changed["channels"]["gameplay_importance"][3], 0.99)
        self.assertEqual(changed["channels"]["gameplay_importance"][4], 0.99)
        self.assertEqual(
            changed["channels"]["gameplay_importance"][0],
            original["channels"]["gameplay_importance"][0],
        )

    def test_face_projection_uses_max_adjacent_value(self):
        projected = map_builder.project_faces_to_components(
            [0.2, 0.9],
            {0: [0, 1, 2], 1: [1, 2, 3]},
            {0: [0, 1, 2], 1: [2, 3, 4]},
            vertex_count=4,
            edge_count=5,
        )
        self.assertEqual(projected["vertex_values"], [0.2, 0.9, 0.9, 0.9])
        self.assertEqual(projected["edge_values"], [0.2, 0.2, 0.9, 0.9, 0.9])

    def test_ai_intent_plan_is_validated(self):
        result = intent_planner.plan_production_intent(
            "会話シーン用",
            "dialogue_character",
            {"triangles": 1000},
            REGIONS,
            {
                "evaluation_mode": "ai_assisted",
                "base_url": "http://127.0.0.1:1234/v1",
                "planner_model": "deepseek-chat",
            },
            client=FakeClient(),
        )
        self.assertEqual(result["mode"], "ai_assisted")
        self.assertEqual(result["plan"]["priority_regions"][0]["region_id"], "material:face_mat")

    def test_ai_failure_falls_back_to_preset(self):
        result = intent_planner.plan_production_intent(
            "会話シーン用",
            "dialogue_character",
            {"triangles": 1000},
            REGIONS,
            {
                "evaluation_mode": "ai_assisted",
                "base_url": "http://127.0.0.1:1234/v1",
                "planner_model": "deepseek-chat",
            },
            client=FailingClient(),
        )
        self.assertEqual(result["mode"], "preset_fallback")
        self.assertTrue(result["fallback_used"])


if __name__ == "__main__":
    unittest.main()
