"""P0統合テスト: 自作ツールの発見・登録、AIツール選択、引数検証・聞き返し、承認実行、verify_with再観測。"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from MayaAgent.scripts.action_executor import ActionExecutor
from MayaAgent.scripts.agent import MayaAIAgent
from MayaAgent.scripts.capabilities import CapabilityProvider
from MayaAgent.scripts.discovery_index import (
    LocalDiscoveryIndex,
    index_runtime_definitions,
    seed_maya_2026,
)
from SonaTools.scripts.capability_discovery import discover


def _create_extension_tool(modules_root: Path, *, verify_status: str = "measured", verify_unchecked=()):
    tool_dir = modules_root / "CustomRenamer"
    scripts_dir = tool_dir / "scripts"
    scripts_dir.mkdir(parents=True)
    (scripts_dir / "__init__.py").write_text("", encoding="utf-8")
    (tool_dir / "tool_info.json").write_text(
        json.dumps(
            {
                "name": "CustomRenamer",
                "version": "1.0.0",
                "capability_provider": {
                    "contract_version": 1,
                    "schema_version": 1,
                    "entry_point": "capability.json",
                    "ids": ["custom.check_names", "custom.rename_nodes", "custom.scene_summary"],
                },
            }
        ),
        encoding="utf-8",
    )
    (scripts_dir / "CAPABILITY.md").write_text(
        "ノードの命名規則チェックと一括リネームを行う自作ツールです。", encoding="utf-8"
    )
    (scripts_dir / "impl.py").write_text(
        f"""
EXECUTED = []

def check_names(targets, request_id):
    findings = [{{
        "target": t,
        "source": "custom.check_names",
        "metric": "naming_ok",
        "value": True,
        "unit": "bool",
        "status": {verify_status!r},
        "conditions": {{"scope": "selection"}},
        "request_id": request_id,
    }} for t in targets]
    return {{"findings": findings, "unchecked": {list(verify_unchecked)!r}, "request_id": request_id}}

def rename_nodes(targets, prefix="chr_", request_id=""):
    EXECUTED.append({{"targets": list(targets), "prefix": prefix}})
    findings = [{{
        "target": t,
        "source": "custom.rename_nodes",
        "metric": "renamed",
        "value": prefix + t.lstrip("|"),
        "unit": "name",
        "status": "success",
        "conditions": {{"prefix": prefix}},
        "request_id": request_id,
    }} for t in targets]
    return {{"findings": findings, "unchecked": [], "request_id": request_id}}

def scene_summary(request_id):
    return {{
        "findings": [{{
            "target": "scene",
            "source": "custom.scene_summary",
            "metric": "node_count",
            "value": 42,
            "unit": "nodes",
            "status": "measured",
            "conditions": {{"scope": "scene"}},
            "request_id": request_id,
        }}],
        "unchecked": [],
        "request_id": request_id,
    }}
""",
        encoding="utf-8",
    )
    (scripts_dir / "capability.json").write_text(
        json.dumps(
            {
                "manifest_version": 1,
                "capabilities": [
                    {
                        "id": "custom.check_names",
                        "version": "1.0.0",
                        "description": "選択ノードの命名規則をチェックする",
                        "risk": "read_only",
                        "entry": "impl:check_names",
                        "selection": "explicit_targets",
                        "agent": {
                            "domains": ["pipeline"],
                            "keywords": ["命名チェック", "名前チェック"],
                            "when_to_use": "ノードの命名規則を確認したいとき",
                        },
                    },
                    {
                        "id": "custom.rename_nodes",
                        "version": "1.0.0",
                        "description": "選択ノードにプレフィックスを付けてリネームする",
                        "risk": "safe_write",
                        "entry": "impl:rename_nodes",
                        "selection": "explicit_targets",
                        "supports_undo": True,
                        "input_schema": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["targets", "prefix"],
                            "properties": {
                                "targets": {
                                    "type": "array",
                                    "minItems": 1,
                                    "maxItems": 64,
                                    "items": {"type": "string", "minLength": 1},
                                },
                                "prefix": {"type": "string", "minLength": 1},
                            },
                        },
                        "agent": {
                            "domains": ["pipeline"],
                            "keywords": ["リネーム", "プレフィックス", "名前変更"],
                            "when_to_use": "ノード名にプレフィックスを付与したいとき",
                            "verify_with": "custom.check_names",
                        },
                    },
                    {
                        "id": "custom.scene_summary",
                        "version": "1.0.0",
                        "description": "シーン全体のノード数サマリーを取得する",
                        "risk": "read_only",
                        "entry": "impl:scene_summary",
                        "selection": "none",
                        "agent": {
                            "domains": ["scene"],
                            "keywords": ["シーンサマリー", "全体ノード数"],
                            "when_to_use": "選択なしでシーン全体の概要を知りたいとき",
                        },
                    },
                ],
            }
        ),
        encoding="utf-8",
    )


class P0ToolIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.executor = ActionExecutor(dispatcher=lambda callback: callback())
        self.executor.cmds = None  # These tools use fake data even when the suite runs under mayapy.

    def _build_provider(self, tmpdir, *, targets=("|hero_mesh",), verify_status="measured", verify_unchecked=()):
        modules_root = Path(tmpdir)
        _create_extension_tool(modules_root, verify_status=verify_status, verify_unchecked=verify_unchecked)
        discovered = discover(modules_root)
        return CapabilityProvider(
            discovered,
            lambda fn: fn(),
            grounding=lambda: {"targets": list(targets)},
            inspector=lambda ts: {"nodes": [{"target": t, "type": "transform"} for t in ts]},
        )

    def test_discovery_index_finds_custom_tool_and_maya_features(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            provider = self._build_provider(tmpdir)
            index = LocalDiscoveryIndex()
            try:
                seed_maya_2026(index, include_features=True)
                snapshot = index_runtime_definitions(
                    index,
                    provider.registry.list_for_context(None),
                    cards=provider.catalog(),
                )
                read_hits = index.search("命名チェック", runtime_snapshot=snapshot)
                self.assertTrue(any(h.stable_id == "custom.check_names" and h.executable for h in read_hits))
                write_hits = index.search("プレフィックス リネーム", runtime_snapshot=snapshot)
                self.assertTrue(any(h.stable_id == "custom.rename_nodes" and not h.executable for h in write_hits))
                feature_hits = index.search("法線 反転", runtime_snapshot=snapshot)
                self.assertTrue(any(h.kind == "maya_command_doc" for h in feature_hits))
            finally:
                index.close()

    def test_research_mode_runs_scene_scoped_and_declared_custom_tools(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            provider = self._build_provider(tmpdir, targets=())
            agent = MayaAIAgent(provider, mode="research")
            result = agent.run("シーンサマリーを教えて")
            self.assertIn(result.status, ("observed", "partial"))
            self.assertEqual({"custom.scene_summary"}, {e.capability for e in result.evidence})

        with tempfile.TemporaryDirectory() as tmpdir:
            provider = self._build_provider(tmpdir, targets=("|pCube1",))
            agent = MayaAIAgent(provider, mode="research")
            result = agent.run("選択中のオブジェクトを命名チェックして")
            self.assertIn(result.status, ("observed", "partial"))
            self.assertIn("custom.check_names", {e.capability for e in result.evidence})

    def test_action_mode_asks_for_missing_arguments_instead_of_guessing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            provider = self._build_provider(tmpdir, targets=("|pCube1",))

            class MissingArgLLM:
                def chat(self, messages):
                    # prefix が欠落したまま能力を選択
                    return json.dumps({"kind": "capability", "name": "custom.rename_nodes", "arguments": {}})

            agent = MayaAIAgent(provider, ai_provider=MissingArgLLM(), mode="action",
                                action_targets=lambda: ["|pCube1"], action_executor=self.executor)
            result = agent.run("プレフィックスを付けてリネームして")
            self.assertEqual("needs_input", result.status)
            self.assertIn("prefix", result.answer)
            self.assertIn("missing:prefix", result.unchecked)

    def test_action_mode_preview_approve_execute_and_reobserve_verify_with(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            provider = self._build_provider(tmpdir, targets=("|pCube1",))

            class ValidLLM:
                def chat(self, messages):
                    if len(messages) == 2:
                        return json.dumps({"kind": "observe", "name": "custom.scene_summary", "arguments": {}})
                    if '"result"' not in messages[-1]["content"]:
                        raise AssertionError(messages[-1])
                    return json.dumps(
                        {
                            "kind": "capability",
                            "name": "custom.rename_nodes",
                            "arguments": {"prefix": "hero_"},
                        }
                    )

            agent = MayaAIAgent(
                provider,
                ai_provider=ValidLLM(),
                mode="action",
                action_executor=self.executor,
                action_targets=lambda: ["|pCube1"],
                approve=lambda plan, info: True,
            )
            preview = agent.run("hero_ プレフィックスでリネームして", preview=True)
            self.assertEqual("planned", preview.status)
            self.assertIsNotNone(preview.prepared)
            self.assertIn("観測 custom.scene_summary", preview.answer)

            executed = agent.run("hero_ プレフィックスでリネームして", prepared=preview.prepared)
            self.assertEqual("success", executed.status)
            self.assertIn("合格 (Passed)", executed.answer)

    def test_action_mode_reports_observation_and_rejects_write_through_read_path(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            provider = self._build_provider(tmpdir, targets=("|pCube1",))
            test = self

            class VerifyingLLM:
                def chat(self, messages):
                    if len(messages) == 2:
                        return json.dumps({"kind": "observe", "name": "custom.rename_nodes", "arguments": {}})
                    if len(messages) == 4:
                        test.assertIn("error", messages[-1]["content"])
                        return json.dumps({"kind": "observe", "name": "custom.scene_summary", "arguments": {}})
                    test.assertIn('"result"', messages[-1]["content"])
                    return json.dumps({"kind": "report", "message": "シーン概要を確認しました"})

            agent = MayaAIAgent(
                provider, ai_provider=VerifyingLLM(), mode="action", action_executor=self.executor,
                action_targets=lambda: ["|pCube1"], approve=lambda p, info: self.fail("unexpected approval"),
            )
            result = agent.run("シーン概要を確認して")
            self.assertEqual("observed", result.status)
            self.assertIsNone(result.plan)
            self.assertIn("custom.scene_summary", result.answer)
            self.assertNotIn("custom.rename_nodes", result.answer)

    def test_action_mode_marks_warning_when_verify_with_has_unchecked(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            provider = self._build_provider(tmpdir, targets=("|pCube1",), verify_unchecked=["unverified_item"])

            class ValidLLM:
                def chat(self, messages):
                    return json.dumps(
                        {
                            "kind": "capability",
                            "name": "custom.rename_nodes",
                            "arguments": {"prefix": "hero_"},
                        }
                    )

            agent = MayaAIAgent(
                provider,
                ai_provider=ValidLLM(),
                mode="action",
                action_executor=self.executor,
                action_targets=lambda: ["|pCube1"],
                approve=lambda plan, info: True,
            )
            result = agent.run("hero_ プレフィックスでリネームして")
            self.assertEqual("warning", result.status)
            self.assertIn("verification_incomplete", result.unchecked)

    def test_rule_based_multi_selection_reset_plans_all_targets(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            provider = self._build_provider(tmpdir, targets=("|c1", "|c2"))
            agent = MayaAIAgent(provider, mode="action", action_targets=lambda: ["|c1", "|c2"])
            plan = agent._rule_based_parse("回転をリセットして", ["|c1", "|c2"])
            self.assertEqual(2, len(plan))
            self.assertEqual({"|c1", "|c2"}, {n for act in plan for n in act.target_nodes})
            scale_plan = agent._rule_based_parse("スケールをリセットして", ["|c1", "|c2"])
            self.assertEqual(2, len(scale_plan))
            self.assertTrue(all(act.local_channels and act.values == (1, 1, 1) for act in scale_plan))


if __name__ == "__main__":
    unittest.main()
