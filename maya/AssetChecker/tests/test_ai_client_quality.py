import unittest
from unittest.mock import patch
from test_requirements import RUNTIME
from ai.client import (OpenAICompatibleClient, AIClientError, AIHTTPError, AIReasoningOnlyError,
                       AITokenLimitError, AISchemaError, parse_json_content)


def reply(content, finish="stop", **message):
    return {"choices": [{"finish_reason": finish, "message": dict(message, content=content)}]}


class ClientQualityTests(unittest.TestCase):
    def client(self):
        return OpenAICompatibleClient(RUNTIME["base_url"], timeout_seconds=1, api_key="local")

    def call(self, client):
        return client.chat_json(model="mock", messages=[], schema_name="test",
            schema={"type": "object", "properties": {"value": {"type": "integer"}},
                    "required": ["value"], "additionalProperties": False})

    def test_strict_malformed_falls_back_and_records_attempts(self):
        client = self.client()
        with patch.object(client, "_request_json", side_effect=[reply("bad"), reply('{"value": 1}')]) as request:
            self.assertEqual(self.call(client), {"value": 1})
        self.assertEqual(request.call_args_list[0].args[2]["response_format"]["type"], "json_schema")
        self.assertEqual(request.call_args_list[1].args[2]["response_format"]["type"], "json_object")
        self.assertEqual(client.last_call["attempts"], 2)
        self.assertTrue(client.last_call["schema_valid"])

    def test_invalid_schema_has_bounded_attempts(self):
        client = self.client()
        with patch.object(client, "_request_json", return_value=reply('{"value": "wrong"}')) as request:
            with self.assertRaises(AISchemaError):
                self.call(client)
        self.assertEqual(request.call_count, 3)
        self.assertFalse(client.last_call["schema_valid"])

    def test_planner_owns_schema_repair_without_client_retry(self):
        from ai.requirements import RequirementPlanner, RequirementSession
        from test_requirements import ready
        import json
        for compatibility in (False, True):
            runtime = dict(RUNTIME, provider="deepseek" if compatibility else "local")
            planner = RequirementPlanner(runtime)
            invalid = ready()
            invalid["spec"]["requirements"] = ["mesh_summary"]
            with patch.object(planner.client, "_request_json", side_effect=[
                    reply(json.dumps(invalid)), reply(json.dumps(ready()))]) as request:
                result = planner.plan(RequirementSession("最大値を検出").snapshot()[1])
            self.assertEqual(result["status"], "ready")
            self.assertEqual(request.call_count, 2)
            correction = request.call_args_list[1].args[2]["messages"][-1]["content"]
            self.assertIn("spec.requirements", correction)
            self.assertIn("nodes", correction)

    def test_unsupported_schema_keyword_falls_back_to_local_validation(self):
        from ai.requirements import RequirementPlanner, RequirementSession
        from test_requirements import ready
        import json
        planner = RequirementPlanner(RUNTIME)
        with patch.object(planner.client, "_request_json", side_effect=[
                AIHTTPError(400, "unsupported contains"), reply(json.dumps(ready()))]) as request:
            self.assertEqual(planner.plan(RequirementSession("依頼").snapshot()[1])["status"], "ready")
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args_list[1].args[2]["response_format"]["type"], "json_object")

    def test_http_auth_and_length_do_not_fallback(self):
        for response in (AIHTTPError(401, "HTTP 401"), reply('{"value": 1}', "length")):
            client = self.client()
            with patch.object(client, "_request_json", side_effect=[response]) as request:
                with self.assertRaises(AIClientError):
                    self.call(client)
            self.assertEqual(request.call_count, 1)

    def test_thinking_json_cannot_be_used_as_final_answer(self):
        self.assertEqual(parse_json_content('<think>{"value": 9}</think>{"value": 1}'), {"value": 1})
        with self.assertRaises(AIReasoningOnlyError):
            parse_json_content('<think>{"value": 9}')
        with self.assertRaises(AIReasoningOnlyError):
            self.client()._content(reply("", reasoning_content='{"value": 9}'))

    def test_reasoning_only_sent_when_capability_is_confirmed(self):
        metadata = {"models": [{"key": "mock", "capabilities": {"reasoning": {"allowed_options": ["off", "on"]}}}]}
        client = self.client()
        client.reasoning = "off"
        with patch.object(client, "_request_json", side_effect=[metadata, {"output": [{"type": "message", "content": '{"value": 1}'}]}]) as request:
            self.call(client)
        self.assertEqual(request.call_args_list[0].args[1], "/api/v1/models")
        self.assertEqual(request.call_args_list[1].args[1], "/api/v1/chat")
        self.assertEqual(request.call_args_list[1].args[2]["reasoning"], "off")
        self.assertFalse(request.call_args_list[1].args[2]["store"])
        self.assertIn('"properties"', request.call_args_list[1].args[2]["system_prompt"])
        client = self.client()
        client.reasoning = "on"
        with patch.object(client, "_request_json", return_value={"models": []}) as request:
            with self.assertRaisesRegex(AIClientError, "対応を確認"):
                self.call(client)
        self.assertEqual(request.call_count, 1)

    def test_default_has_no_extra_reasoning_parameter(self):
        client = self.client()
        with patch.object(client, "_request_json", return_value=reply('{"value": 1}')) as request:
            self.call(client)
        payload = request.call_args.args[2]
        self.assertNotIn("thinking", payload)
        self.assertNotIn("reasoning_effort", payload)

    def test_planner_normalizes_omitted_unused_top_level_fields(self):
        from ai.requirements import RequirementPlanner, RequirementSession
        from test_requirements import ready
        import json
        planner = RequirementPlanner(dict(RUNTIME, provider="deepseek"))
        omitted = ready()
        omitted.pop("alternative")
        omitted.pop("definition")
        omitted.pop("logic")
        omitted.pop("questions")
        omitted.pop("reason")
        with patch.object(planner.client, "_request_json", side_effect=[reply(json.dumps(omitted))]) as request:
            result = planner.plan(RequirementSession("メッシュに問題があるモデルをワーニングに").snapshot()[1])
        self.assertEqual(result["status"], "ready")
        self.assertEqual(request.call_count, 1)

    def test_schema_error_feedback_includes_field_names_and_previous_payload(self):
        from ai.requirements import RequirementPlanner, RequirementSession
        from test_requirements import ready
        import json
        planner = RequirementPlanner(dict(RUNTIME, provider="deepseek"))
        bad = ready()
        bad["unexpected_note"] = "extra"
        with patch.object(planner.client, "_request_json", side_effect=[
                reply(json.dumps(bad)), reply(json.dumps(ready()))]) as request:
            result = planner.plan(RequirementSession("メッシュに問題があるモデルをワーニングに").snapshot()[1])
        self.assertEqual(result["status"], "ready")
        self.assertEqual(request.call_count, 2)
        correction = json.loads(request.call_args_list[1].args[2]["messages"][-1]["content"])
        self.assertIn("未対応=unexpected_note", correction["error"])
        self.assertIsNotNone(correction["previous"])
        self.assertEqual(correction["previous"]["unexpected_note"], "extra")

    def test_planner_wraps_bare_spec_response(self):
        from ai.requirements import RequirementPlanner, RequirementSession
        from test_requirements import SPEC
        import json
        planner = RequirementPlanner(dict(RUNTIME, provider="deepseek"))
        bare_spec = dict(SPEC, collector_plan=None, collector_source=None)
        with patch.object(planner.client, "_request_json", side_effect=[reply(json.dumps(bare_spec))]) as request:
            result = planner.plan(RequirementSession("最大値を検出").snapshot()[1])
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["spec"]["name"], SPEC["name"])
        self.assertEqual(request.call_count, 1)

    def test_planner_wraps_bare_definition_response(self):
        from ai.requirements import RequirementPlanner, RequirementSession
        from ai.schemas import agent_response_example
        import json
        planner = RequirementPlanner(dict(RUNTIME, provider="deepseek"))
        bare_definition = agent_response_example()["definition"]
        with patch.object(planner.client, "_request_json", side_effect=[reply(json.dumps(bare_definition))]) as request:
            result = planner.plan(RequirementSession("名前にexampleを含む").snapshot()[1])
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["definition"]["id"], bare_definition["id"])
        self.assertIsNone(result["spec"])
        self.assertEqual(request.call_count, 1)

    def test_planner_bare_spec_does_not_bypass_answered_receipt_check(self):
        from ai.requirements import RequirementPlanner, RequirementSession
        from test_requirements import SPEC, clarify, ready
        import json
        planner = RequirementPlanner(dict(RUNTIME, provider="deepseek"))
        session = RequirementSession("最大値を検出")
        session.apply(clarify(), 0)
        session.answer({"metric": "triangle_count"})
        bare_spec = dict(SPEC, collector_plan=None, collector_source=None)
        with patch.object(planner.client, "_request_json", side_effect=[
                reply(json.dumps(bare_spec)), reply(json.dumps(ready(session.answers)))]) as request:
            result = planner.plan(session.snapshot()[1])
        self.assertEqual(result["status"], "ready")
        self.assertEqual(request.call_count, 2)
        correction = json.loads(request.call_args_list[1].args[2]["messages"][-1]["content"])
        self.assertIn("一致", correction["error"])

    def test_schema_error_preserves_raw_payload_without_polluting_keys(self):
        from ai.requirements import RequirementPlanner, RequirementSession
        from test_requirements import ready
        import json
        planner = RequirementPlanner(dict(RUNTIME, provider="deepseek"))
        broken = {"unexpected_only": 1}
        with patch.object(planner.client, "_request_json", side_effect=[
                reply(json.dumps(broken)), reply(json.dumps(ready()))]) as request:
            result = planner.plan(RequirementSession("最大値を検出").snapshot()[1])
        self.assertEqual(result["status"], "ready")
        self.assertEqual(request.call_count, 2)
        correction = json.loads(request.call_args_list[1].args[2]["messages"][-1]["content"])
        self.assertEqual(correction["previous"], broken)
        self.assertIn("不足=alternative,definition,logic,questions,reason,resolved_answers,spec,status", correction["error"])
        self.assertIn("未対応=unexpected_only", correction["error"])
