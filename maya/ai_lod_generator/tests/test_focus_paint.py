import unittest

from scripts.semantic import focus_ai, focus_paint, importance_layers
from scripts.ai.lm_studio_client import LMStudioClient, choose_models


def grid_mesh(n=20):
    vertices = [(x / n, y / n, 0.0) for y in range(n + 1) for x in range(n + 1)]
    polygons = [(y * (n + 1) + x, y * (n + 1) + x + 1, (y + 1) * (n + 1) + x + 1, (y + 1) * (n + 1) + x)
                for y in range(n) for x in range(n)]
    return {"vertices": vertices, "polygons": polygons}


PIN = {"face_id": 210, "label": "肘", "importance": 0.9}


class FakeClient:
    def __init__(self, answers, models=("qwen-vl-7b",)):
        self.answers, self.models, self.calls = list(answers), list(models), []

    def list_models(self):
        return self.models

    def chat_json(self, **kwargs):
        self.calls.append(kwargs)
        return self.answers.pop(0)


AI = {"evaluation_mode": "ai_assisted", "use_vlm": True}


def area(radius, strength):
    return {"id": 1, "radius": radius, "strength": strength, "reason": ""}


class FocusPaintTests(unittest.TestCase):
    def combined(self, layers):
        return importance_layers.combined(importance_layers.composite(layers), layers["ai"]["channel_mix"])

    def test_pin_is_blurred_and_background_is_low(self):
        layers, info = focus_ai.run(grid_mesh(), [PIN], [], "", {"evaluation_mode": "rule_based"})
        values = self.combined(layers)
        self.assertAlmostEqual(values[210], 0.9, places=2)
        self.assertGreater(values[210], values[211])
        self.assertGreater(values[211], values[105])  # 105: far from the pin and the outline
        self.assertEqual(info["mode"], "fallback")
        self.assertTrue(info["reason"])

    def test_ai_plan_and_lenient_review_adjusts_once(self):
        client = FakeClient([{"areas": [area(0.05, 0.8)]},
                             {"acceptable": False, "comment": "狭い", "areas": [area(0.15, 1.0)]},
                             {"acceptable": True, "comment": "OK", "areas": []}])
        layers, info = focus_ai.run(grid_mesh(), [PIN], [], "関節", AI, client=client)
        self.assertEqual((info["mode"], info["route"], info["reviews"], info["review"]), ("ai", "vlm", 2, "OK"))
        self.assertAlmostEqual(info["areas"][0]["radius"], 0.15)
        self.assertAlmostEqual(self.combined(layers)[210], 1.0, places=2)
        self.assertEqual(client.calls[0]["messages"][1]["content"][1]["type"], "image_url")

    def test_text_only_model_skips_review(self):
        client = FakeClient([{"areas": [area(0.05, 0.8)]}], models=("text-only-7b",))
        _layers, info = focus_ai.run(grid_mesh(), [PIN], [], "", AI, client=client)
        self.assertEqual((info["mode"], info["reviews"]), ("ai", 0))
        self.assertTrue(info["review"])

    def test_paint_seeds_persist_and_low_paint_removes(self):
        mesh = grid_mesh()
        layers, _info = focus_ai.run(mesh, [], [0, 1, 399], "", {})
        self.assertEqual(len(layers["ai"]["focus"]["areas"]), 2)
        self.assertEqual(focus_paint.painted_seeds(layers), [0, 1, 399])
        edited = importance_layers.paint(layers, "combined", [399], 0.1)
        edited = importance_layers.paint(edited, "combined", [200], 0.95)
        self.assertEqual(focus_paint.painted_seeds(edited), [0, 1, 200])

    def test_nothing_specified_is_an_error(self):
        with self.assertRaises(ValueError):
            focus_ai.run(grid_mesh(), [], [], "", {})


class DeepSeekTests(unittest.TestCase):
    def test_deepseek_flash_reads_images_and_thinking_is_off(self):
        self.assertEqual(choose_models(["deepseek-flash", "deepseek-v4-pro"])["vision_model"], "deepseek-flash")
        sent = []

        class Client(LMStudioClient):
            def _request_json(self, method, path, payload=None):
                sent.append(payload)
                return {"choices": [{"message": {"content": "{}"}}]}

        Client("https://api.deepseek.com/v1").chat_json("deepseek-flash", [], "s", {})
        self.assertEqual(sent[0]["thinking"], {"type": "disabled"})


class EmptyContentTests(unittest.TestCase):
    def test_empty_content_retries_with_more_tokens(self):
        sent = []

        class Client(LMStudioClient):
            def _request_json(self, method, path, payload=None):
                sent.append(payload["max_tokens"])
                content = "" if len(sent) == 1 else '{"a": 1}'
                return {"choices": [{"message": {"content": content}, "finish_reason": "length"}]}

        self.assertEqual(Client("http://127.0.0.1:1").chat_json("m", [], "s", {}, max_tokens=3000), {"a": 1})
        self.assertEqual(sent, [3000, 9000])


if __name__ == "__main__":
    unittest.main()
