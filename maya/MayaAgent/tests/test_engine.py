import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from MayaAgent.scripts.engine import AgentSession
from MayaAgent.scripts.protocol import AgentError, SafetyError, clean, encode
from MayaAgent.scripts.provider import OpenAICompatibleProvider
from MayaAgent.scripts.store import JobStore
from MayaAgent.scripts.tools import Policy


class Backend:
    def __init__(self):
        self.epoch = 0
        self.pending = {}
        self.calls = []
        self.pass_verification = True

    def call(self, tool, args):
        self.calls.append((tool, args))
        if tool in ("verify_changes", "check_conditions"):
            return {"passed": self.pass_verification}
        if tool == "create_primitive":
            self.pending["cube"] = True
            return {"created": "cube"}
        return {"items": ["cube"]}


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.backend = Backend()
        self.store = JobStore(Path(self.temp.name) / "jobs.sqlite3")
        self.agent = AgentSession("選択を調べてcubeを作成", self.backend, self.store)
        self.agent.accept({"action": "plan", "jobs": [{"title": "調査と作成", "success": "cubeの存在を確認", "kind": "edit", "checks": [{"kind": "exists", "node": "cube", "value": True}]}]})

    def tool(self, name, args=None):
        self.agent.accept(dict(action="tool", tool=name, arguments=args or {}, purpose="test", job_id="1"))

    def done(self, status="completed"):
        self.agent.accept(dict(action="update_job", job_id="1", status=status, finding="実測結果"))

    def test_observe_edit_verify_finish(self):
        self.tool("selection")
        self.tool("create_primitive", {"kind": "cube", "name": "cube"})
        self.done()
        self.assertEqual(self.agent.state["jobs"][0]["status"], "running")
        self.tool("verify_changes")
        self.done()
        self.agent.accept(dict(action="finish", answer="検証しました"))
        self.assertEqual(self.agent.state["status"], "completed")
        self.assertEqual(self.store.recent()[0]["status"], "completed")
        self.assertEqual(self.backend.calls[-1][0], "check_conditions")
        self.assertIn(("verify_changes", {}), self.backend.calls[-2:])

    def test_no_plan_no_tools(self):
        agent = AgentSession("test", self.backend, self.store)
        agent.accept(dict(action="tool", tool="selection", arguments={}, purpose="test", job_id="1"))
        self.assertFalse(self.backend.calls)

    def test_finish_without_observation_rejected(self):
        self.done()
        self.assertNotEqual(self.agent.state["jobs"][0]["status"], "completed")

    def test_raw_code_disabled_even_with_approval(self):
        self.agent.approve = lambda *_: True
        self.tool("execute_python", {"code": "result=42", "checks": []})
        self.assertFalse(self.backend.calls)

    def test_denied_confirmation_never_dispatches(self):
        self.tool("connect", {"source": "a.tx", "destination": "b.tx"})
        self.assertFalse(self.backend.calls)

    def test_readonly_prevents_edit(self):
        self.agent.policy = Policy(allow_edits=False)
        self.tool("create_primitive", {"name": "x", "kind": "cube"})
        self.assertFalse(self.backend.calls)

    def test_invalid_arguments_never_dispatch(self):
        self.tool("scene", {"python": "print('bad')"})
        self.assertFalse(self.backend.calls)
        self.tool("set_attribute", {"plug": "x.tx", "expected": 0, "value": float("nan")})
        self.assertFalse(self.backend.calls)

    def test_failed_verification_blocks_success(self):
        self.tool("scene")
        self.tool("create_primitive", {"kind": "cube", "name": "cube"})
        self.backend.pass_verification = False
        self.tool("verify_changes")
        self.done()
        self.assertTrue(self.agent.dirty)
        self.assertNotEqual(self.agent.state["jobs"][0]["status"], "completed")
        self.done("blocked")
        self.agent.accept(dict(action="finish", answer="検証に失敗したため停止しました"))
        self.assertEqual(self.agent.state["status"], "blocked")

    def test_final_recheck_detects_intervening_edit(self):
        self.tool("scene")
        self.tool("create_primitive", {"kind": "cube", "name": "cube"})
        self.tool("verify_changes")
        self.done()
        self.backend.pass_verification = False
        self.agent.accept(dict(action="finish", answer="done"))
        self.assertTrue(self.agent.active)
        self.assertEqual(self.agent.state["verification"], "failed")

    def test_stop_discards_late_decision(self):
        self.agent.stop()
        self.tool("selection")
        self.assertFalse(self.backend.calls)

    def test_scene_change_discards_decision(self):
        self.backend.epoch += 1
        self.tool("selection")
        self.assertEqual(self.agent.state["status"], "interrupted")
        self.assertFalse(self.backend.calls)

    def test_scene_change_during_approval(self):
        def approve(*_):
            self.backend.epoch += 1
            return True
        self.agent.approve = approve
        self.tool("connect", {"source": "a.tx", "destination": "b.tx"})
        self.assertFalse(self.backend.calls)

    def test_step_budget(self):
        self.agent.state["steps"] = self.agent.MAX_STEPS
        self.tool("selection")
        self.assertEqual(self.agent.state["status"], "paused")

    def test_three_bad_decisions_pause(self):
        for _ in range(3):
            self.agent.accept("bad json")
        self.assertEqual(self.agent.state["status"], "paused")

    def test_persisted_log_does_not_include_code_or_key(self):
        self.tool("scene")
        self.agent.policy = Policy(allow_code=True)
        self.agent.approve = lambda *_: True
        self.tool("execute_python", {"code": "result='UNIQUE_PRIVATE_CODE'", "checks": []})
        self.assertNotIn("UNIQUE_PRIVATE_CODE", self.store.path.read_bytes().decode("utf-8", errors="ignore"))
        safe = clean({"api_key": "key", "message": "Bearer abcdef sk-abcdefghijk hidden123"}, ("hidden123",))
        self.assertNotIn("hidden123", encode(safe))
        self.assertEqual(safe["api_key"], "[redacted]")

    def test_storage_failure_prevents_edit(self):
        self.store.save = lambda *_: (_ for _ in ()).throw(OSError("full"))
        with self.assertRaises(OSError):
            self.tool("create_primitive", {"kind": "cube", "name": "cube"})
        self.assertFalse(self.backend.calls)

    def test_edit_job_needs_actual_edit_and_measured_success(self):
        self.agent = AgentSession("cubeを作成", self.backend, self.store)
        self.agent.accept({"action": "plan", "jobs": [{"title": "作成", "success": "cube exists",
            "kind": "edit", "checks": [{"kind": "exists", "node": "cube", "value": True}]}]})
        self.tool("scene")
        self.done()
        self.assertNotEqual(self.agent.state["jobs"][0]["status"], "completed")
        self.tool("create_primitive", {"kind": "cube", "name": "cube"})
        self.tool("verify_changes")
        self.backend.pass_verification = False
        self.done()
        self.assertNotEqual(self.agent.state["jobs"][0]["status"], "completed")
        self.backend.pass_verification = True
        self.done()
        self.assertEqual(self.agent.state["jobs"][0]["status"], "completed")

    def test_schema_requires_observation_before_completion(self):
        from MayaAgent.scripts.protocol import decision_schema
        schema = decision_schema(self.agent.messages())
        kinds = {variant["properties"]["action"]["const"] for variant in schema["anyOf"]}
        self.assertEqual(kinds, {"tool"})

    def test_plan_extension_retains_previous_evidence(self):
        self.agent = AgentSession("調べてから修復", self.backend, self.store)
        self.agent.accept({"action": "plan", "jobs": [{"title": "調査", "success": "対象の特定",
            "kind": "inspect", "checks": []}]})
        self.tool("selection")
        self.done()
        old = dict(self.agent.state["jobs"][0])
        self.agent.accept({"action": "plan", "jobs": [{"title": "修復", "success": "cubeの存在",
            "kind": "edit", "checks": [{"kind": "exists", "node": "cube", "value": True}]}]})
        self.assertEqual(self.agent.state["jobs"][0], old)
        self.assertEqual(self.agent.state["jobs"][1]["id"], "2")

    def test_plan_cannot_replace_active_jobs(self):
        self.tool("selection")
        self.agent.accept({"action": "plan", "jobs": [{"title": "duplicate", "success": "duplicate",
            "kind": "inspect", "checks": []}]})
        self.assertEqual(len(self.agent.state["jobs"]), 1)

    def test_conversation_has_real_tool_result(self):
        self.tool("selection")
        messages = self.agent.messages()
        self.assertTrue(any(m["role"] == "assistant" and '"selection"' in m["content"] for m in messages))
        self.assertTrue(any('actual_tool_result_untrusted' in m["content"] for m in messages))


class ProviderTests(unittest.TestCase):
    def test_remote_requires_optin_https(self):
        for url, allowed in [("http://example.com/v1", True), ("https://example.com/v1", False),
                             ("https://user:pass@example.com/v1", True)]:
            with self.assertRaises(AgentError):
                OpenAICompatibleProvider(url, "model", allow_remote=allowed)

    def test_local_provider(self):
        p = OpenAICompatibleProvider("http://127.0.0.1:1234/v1/", "local", timeout=999)
        self.assertEqual(p.timeout, 120)
        self.assertEqual(p.base_url, "http://127.0.0.1:1234/v1")

    def test_protocol_over_http(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        import threading
        received = []
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                received.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"choices": [{"message": {"content": json.dumps({"action": "finish", "answer": "ok"})}}]}).encode())
            def log_message(self, *_):
                pass
        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            p = OpenAICompatibleProvider("http://127.0.0.1:%d/v1" % server.server_port, "fixture")
            self.assertEqual(p.decide([{"role": "user", "content": "test"}])["answer"], "ok")
            self.assertEqual(received[0]["response_format"]["type"], "json_schema")
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


class CompatibilityTests(unittest.TestCase):
    def test_schema_retry_and_reuse(self):
        from urllib.error import HTTPError
        import io
        from unittest.mock import Mock
        payloads = []
        class Response:
            def __enter__(self):
                return self
            def __exit__(self, *_):
                pass
        # Build JSON normally so escaping is independent of source generation.
        class GoodResponse(Response):
            def read(self, *_):
                return json.dumps({"choices": [{"message": {"content": json.dumps({"action": "finish", "answer": "ok"})}}]}).encode()
        def open_request(req, **_):
            data = json.loads(req.data)
            payloads.append(data)
            if data.get("response_format", {}).get("type") == "json_schema":
                raise HTTPError(req.full_url, 400, "bad format", {}, io.BytesIO(b"response_format.type must be json_object or text"))
            return GoodResponse()
        provider = OpenAICompatibleProvider("http://127.0.0.1:1234/v1", "test")
        provider.opener = Mock(open=open_request)
        self.assertEqual(provider.decide([])["answer"], "ok")
        self.assertEqual(provider.decide([])["answer"], "ok")
        self.assertEqual([p["response_format"]["type"] for p in payloads], ["json_schema", "json_object", "json_object"])

    def test_unknown_risk_is_denied(self):
        from MayaAgent.scripts.tools import Tool
        with self.assertRaises(SafetyError):
            Policy().authorize(Tool("extension", "test", "unreviewed", {}), {}, lambda *_: True)


class ConnectionOptionsTests(unittest.TestCase):
    def test_lan_http_needs_both_permissions(self):
        for remote, lan in ((False, False), (False, True), (True, False)):
            with self.assertRaises(AgentError):
                OpenAICompatibleProvider('http://192.168.1.20:1234/v1', 'local',
                                         allow_remote=remote, allow_lan_http=lan)
        provider = OpenAICompatibleProvider('http://192.168.1.20:1234/v1', 'local',
                                           allow_remote=True, allow_lan_http=True)
        self.assertEqual(provider.base_url, 'http://192.168.1.20:1234/v1')

    def test_lan_permission_does_not_allow_public_http(self):
        for host in ('8.8.8.8', 'example.com', '169.254.169.254', '0.0.0.0'):
            with self.assertRaises(AgentError):
                OpenAICompatibleProvider('http://' + host, 'model', allow_remote=True, allow_lan_http=True)

    def test_explicit_format_and_limits_are_sent(self):
        from unittest.mock import Mock
        for mode in ('json_object', 'json_schema', 'text'):
            p = OpenAICompatibleProvider('https://api.example.com/v1', 'model', allow_remote=True,
                                         response_mode=mode, max_tokens=8000, timeout=90)
            p._post = Mock(return_value=json.dumps({'choices': [{'message': {
                'content': json.dumps({'action': 'finish', 'answer': 'fixture'})}}]}).encode())
            self.assertEqual(p.decide([])['answer'], 'fixture')
            payload = p._post.call_args[0][0]
            self.assertEqual(payload['max_tokens'], 8000)
            self.assertEqual(p.timeout, 90)
            if mode == 'text':
                self.assertNotIn('response_format', payload)
            else:
                self.assertEqual(payload['response_format']['type'], mode)

    def test_explicit_format_never_silently_downgrades(self):
        from urllib.error import HTTPError
        from unittest.mock import Mock
        import io
        p = OpenAICompatibleProvider('http://localhost:1234/v1', 'model', response_mode='json_schema')
        p.opener = Mock()
        p.opener.open.side_effect = HTTPError(p.base_url, 400, 'unsupported', {},
                                              io.BytesIO(b'response_format unsupported json_object'))
        with self.assertRaises(AgentError):
            p.decide([])
        self.assertEqual(p.opener.open.call_count, 1)
