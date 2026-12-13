from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_ROOT = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_ROOT))

from ai.client import AIClientError, OpenAICompatibleClient, parse_json_content
from ai.settings_store import (
    SETTINGS_OPTION_VAR,
    _pin_digest,
    load_settings,
    normalize_settings,
    runtime_settings,
    save_settings,
    unlock_keychain_credential,
)
from ai.validator_agent import ValidatorAgent


class FakeCmds:
    def __init__(self): self.values = {}
    def optionVar(self, **kwargs):
        if "exists" in kwargs: return kwargs["exists"] in self.values
        if "query" in kwargs: return self.values[kwargs["query"]]
        if "stringValue" in kwargs:
            key, value = kwargs["stringValue"]
            self.values[key] = value
            return None
        if "remove" in kwargs: self.values.pop(kwargs["remove"], None)


class FakeClient:
    responses = []
    def __init__(self, *args, **kwargs): pass
    def chat_json(self, **kwargs): return self.responses.pop(0)


def draft_response(status="ok"):
    definition = {
        "schema_version": 1,
        "id": "triangle_limit_100k",
        "name": "三角形数上限",
        "tooltip": "三角形数を確認します。",
        "order": 100,
        "tags": ["geometry"],
        "severity": "fail",
        "scope": "scene",
        "target": {"kind": "mesh_transform"},
        "condition": {
            "type": "metric_compare", "metric": "triangle_count", "attribute": None,
            "operator": ">", "value": 100000, "expected": None, "node_type": None,
            "pattern": None, "child_type": None,
        },
        "issue_template": "{asset} actual={actual} expected={expected}",
        "hint": "LODを検討してください。",
    }
    return {
        "status": status,
        "definition": definition if status == "ok" else None,
        "reason": "unsupported" if status != "ok" else "",
        "required_capability": "animation_sampling" if status != "ok" else "",
        "duplicate_candidates": [],
    }


class AISettingsAndClientTests(unittest.TestCase):
    def test_secret_is_not_persisted(self):
        cmds = FakeCmds()
        save_settings(
            cmds,
            {
                "provider": "deepseek",
                "deepseek_model": "model",
                "remote_acknowledged": True,
                "api_key": "secret",
            },
        )
        self.assertNotIn("secret", cmds.values[SETTINGS_OPTION_VAR])
        self.assertNotIn("api_key", json.loads(cmds.values[SETTINGS_OPTION_VAR]))
        self.assertEqual(load_settings(FakeCmds())["provider"], "local")

    def test_deepseek_env_fallback(self):
        with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": "secret"}, clear=False):
            runtime = runtime_settings(
                {"provider": "deepseek", "deepseek_model": "model", "remote_acknowledged": True}
            )
        self.assertEqual(runtime["api_key"], "secret")

    def test_trace_logging_setting_is_persisted_in_runtime(self):
        cmds = FakeCmds()
        saved = save_settings(cmds, {"trace_logging_enabled": True})
        runtime = runtime_settings(saved)
        self.assertTrue(saved["trace_logging_enabled"])
        self.assertTrue(runtime["trace_logging_enabled"])

    def test_pin_is_four_digits_and_only_hash_is_persistable(self):
        with self.assertRaisesRegex(ValueError, "4桁"):
            _pin_digest("123", "00112233445566778899aabbccddeeff")
        settings = normalize_settings({
            "deepseek_keychain_enabled": True,
            "deepseek_pin_salt": "00112233445566778899aabbccddeeff",
            "deepseek_pin_hash": _pin_digest("1234", "00112233445566778899aabbccddeeff"),
        })
        self.assertTrue(settings["deepseek_keychain_enabled"])
        self.assertNotEqual(settings["deepseek_pin_hash"], "1234")
        self.assertNotIn("api_key", json.dumps(settings))

    def test_unlock_rejects_wrong_pin_before_keychain_access(self):
        settings = {
            "deepseek_pin_salt": "00112233445566778899aabbccddeeff",
            "deepseek_pin_hash": _pin_digest("1234", "00112233445566778899aabbccddeeff"),
        }
        with self.assertRaisesRegex(ValueError, "正しくありません"):
            unlock_keychain_credential(settings, "9999")

    def test_json_parser(self):
        self.assertTrue(parse_json_content('{"ok": true}')["ok"])
        self.assertTrue(parse_json_content('```json\n{"ok": true}\n```')["ok"])
        with self.assertRaises(AIClientError):
            parse_json_content("hello")
        with self.assertRaisesRegex(AIClientError, "本文が空"):
            parse_json_content(" \n\t")

    def test_deepseek_compatibility_payload_disables_thinking(self):
        client = OpenAICompatibleClient("https://example.com/v1", timeout_seconds=1, api_key="secret")
        response = {
            "choices": [{
                "finish_reason": "stop",
                "message": {"content": '{"ok": true}'},
            }],
            "usage": {"completion_tokens": 12},
        }
        with mock.patch.object(client, "_request_json", return_value=response) as request_json:
            result = client.chat_json(
                model="deepseek-v4-flash",
                messages=[{"role": "system", "content": "Return JSON."}],
                schema_name="test",
                schema={"type": "object"},
                json_example={"example_validator": True},
                use_compatibility_mode=True,
                disable_thinking=True,
            )
        payload = request_json.call_args.args[2]
        self.assertTrue(result["ok"])
        self.assertEqual(payload["response_format"], {"type": "json_object"})
        self.assertEqual(payload["thinking"], {"type": "disabled"})
        self.assertEqual(payload["max_tokens"], 4096)
        self.assertIn("format example only", payload["messages"][0]["content"])
        self.assertIn("example_validator", payload["messages"][0]["content"])

    def test_length_finish_reason_has_specific_error(self):
        client = OpenAICompatibleClient("https://example.com/v1", timeout_seconds=1, api_key="secret")
        response = {
            "choices": [{
                "finish_reason": "length",
                "message": {"content": '{"status":"ok","definition":'},
            }],
            "usage": {
                "completion_tokens": 4096,
                "completion_tokens_details": {"reasoning_tokens": 3500},
            },
        }
        with self.assertRaisesRegex(AIClientError, "出力上限"):
            client._content(response)

    def test_deepseek_retries_once_when_json_content_is_empty(self):
        client = OpenAICompatibleClient("https://example.com/v1", timeout_seconds=1, api_key="secret")
        responses = [
            {
                "choices": [{"finish_reason": "stop", "message": {"content": ""}}],
                "usage": {"completion_tokens": 0},
            },
            {
                "choices": [{
                    "finish_reason": "stop",
                    "message": {"content": '{"ok": true}'},
                }],
                "usage": {"completion_tokens": 4},
            },
        ]
        logs = []
        client.log_callback = logs.append
        client.error_log_callback = logs.append
        with mock.patch.object(client, "_request_json", side_effect=responses) as request_json:
            result = client.chat_json(
                model="deepseek-v4-flash",
                messages=[{"role": "system", "content": "Return JSON."}],
                schema_name="test",
                schema={"type": "object"},
                json_example={"ok": True},
                use_compatibility_mode=True,
                disable_thinking=True,
            )
        self.assertTrue(result["ok"])
        self.assertEqual(request_json.call_count, 2)
        retry_payload = request_json.call_args_list[1].args[2]
        self.assertIn("previous response", retry_payload["messages"][-1]["content"])
        self.assertTrue(any("[AI ERROR] JSON解析前のAI出力" in line for line in logs))
        self.assertTrue(any("[AI RETRY]" in line for line in logs))


class ValidatorAgentTests(unittest.TestCase):
    def runtime(self):
        return {
            "provider": "local",
            "base_url": "http://localhost:1234/v1",
            "model": "test",
            "timeout_seconds": 1,
            "api_key": "local",
        }

    def test_generate_attaches_trusted_source(self):
        FakeClient.responses = [draft_response()]
        result = ValidatorAgent([], client_factory=FakeClient).generate("test prompt", self.runtime())
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.definition["source"]["prompt"], "test prompt")

    def test_unsupported_and_duplicate_warning(self):
        FakeClient.responses = [draft_response("unsupported")]
        unsupported = ValidatorAgent([], client_factory=FakeClient).generate("animation", self.runtime())
        self.assertEqual(unsupported.status, "unsupported")
        FakeClient.responses = [draft_response()]
        duplicate = ValidatorAgent(
            [{"category": "Geometry", "name": "三角形数上限", "tooltip": "triangle", "tags": ["geometry"]}],
            client_factory=FakeClient,
        ).generate("test", self.runtime())
        self.assertIn("三角形数上限", duplicate.duplicate_candidates)

    def test_deepseek_uses_compatibility_mode_without_thinking(self):
        FakeClient.responses = [draft_response()]
        runtime = self.runtime()
        runtime["provider"] = "deepseek"
        client = FakeClient()
        with mock.patch.object(FakeClient, "chat_json", wraps=client.chat_json) as chat_json:
            ValidatorAgent([], client_factory=lambda *args, **kwargs: client).generate("test", runtime)
        kwargs = chat_json.call_args.kwargs
        self.assertTrue(kwargs["use_compatibility_mode"])
        self.assertTrue(kwargs["disable_thinking"])

    def test_repair_result_becomes_final_definition(self):
        invalid = draft_response()
        invalid["definition"]["id"] = "../invalid"
        repaired = draft_response()
        repaired["definition"]["id"] = "triangle_limit_repaired"
        FakeClient.responses = [invalid, repaired]
        logs = []
        result = ValidatorAgent(
            [], client_factory=FakeClient, log_callback=logs.append
        ).generate("repair test", self.runtime())
        self.assertEqual(result.definition["id"], "triangle_limit_repaired")
        self.assertTrue(any("[AI REPAIR]" in line for line in logs))


if __name__ == "__main__":
    unittest.main()
