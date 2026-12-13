"""Explicit mock/live benchmark. No scene access, inferred scores, or saved checks."""
from __future__ import annotations
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ai.requirements import RequirementPlanner, RequirementSession, checked_plan
from ai.python_agent import PythonAgent
from python_validation.engine import test_package


CASES = [
    {"id": "extrema", "request": "シーン全体のメッシュで三角形数が最大のものを検出。同数はすべて検出。除外なし。Warningとして対象と理由を一覧表示。",
     "answers": {"polygon_metric": "triangle_count", "scope": "scene", "tie_handling": "all", "severity": "warning"}},
    {"id": "clarification", "request": "一番ポリゴン数が多いものを検出したい",
     "answers": {"polygon_metric": "triangle_count", "scope": "scene", "tie_handling": "all", "severity": "warning"}},
    {"id": "threshold", "request": "選択したメッシュの三角形数が100000を超えたらFail。100000ちょうどは正常。除外なし。対象と理由を一覧表示。",
     "answers": {"polygon_metric": "triangle_count", "scope": "selection", "severity": "fail"}},
    {"id": "unsupported", "request": "メッシュを自動で削除して軽くしてほしい", "answers": {}, "expected_status": "unsupported"},
]


def mock_response(context, case):
    """Scripted protocol fixture, not a measurement of any real model."""
    response = {"status": "ready", "questions": [], "reason": "", "alternative": "",
                "resolved_answers": [{"id": k, "value": v} for k, v in context["answers"].items()],
                "definition": None, "spec": None, "logic": None}
    if case["id"] == "unsupported":
        return dict(response, status="unsupported", reason="削除には未対応です。", alternative="三角形数の検査はできます。")
    if case["id"] == "clarification" and not context["answers"]:
        return dict(response, status="needs_clarification", questions=[{
            "id": "polygon_metric", "label": "計測方法は？", "kind": "single",
            "options": [{"value": "triangle_count", "label": "三角形数"}], "recommended": ["triangle_count"]}])
    if case["id"] == "threshold":
        from ai.schemas import agent_response_example
        draft = agent_response_example()["definition"]
        draft.update(name="三角形数上限", scope="selection", severity="fail", target={"kind": "mesh_shape"})
        draft["condition"].update(metric="triangle_count", operator=">", value=100000)
        return dict(response, definition=draft)
    spec = {"name": "最大三角形数", "scope": "scene", "target": "mesh_shape", "requirements": ["nodes", "mesh_summary"],
            "rules": [{"id": "R1", "condition": "最大を検出", "severity": "warning"}], "exceptions": "なし", "assumptions": "同数はすべて"}
    return dict(response, spec=spec, logic={"operation": "maximum", "metric": "triangle_count", "ties": "all", "exclude_names": []})


def evaluate(runtime, case, mode, executable=""):
    started = time.perf_counter()
    row = {"mode": mode, "model": runtime["model"], "provider": runtime["provider"], "case": case["id"],
           "reasoning": runtime.get("reasoning", "auto"), "requirement_ready": False, "expected_status_met": False,
           "question_rounds": 0, "question_count": 0, "question_appropriateness": None,
           "json_schema_success": False, "python_generated": None, "tests_passed": None,
           "ai_attempts": 0, "ai_retries": 0, "generation_seconds": None, "error": ""}
    session = RequirementSession(case["request"])
    planner = RequirementPlanner(runtime) if mode == "live" else None
    try:
        for _ in range(session.max_rounds + 1):
            revision, context = session.snapshot()
            row["json_schema_success"] = False
            try:
                response = planner.plan(context) if planner else checked_plan(mock_response(context, case), runtime, session.original_request)
                row["json_schema_success"] = True
            finally:
                if planner:
                    attempts = planner.client.last_call.get("attempts", 0)
                    row["ai_attempts"] += attempts
                    row["ai_retries"] += max(0, attempts - 1)
            session.apply(response, revision)
            row["question_rounds"] = session.rounds
            row["question_count"] += len(session.pending)
            if session.status != "needs_clarification":
                break
            missing = [k for k in session.pending if k not in case["answers"]]
            if missing:
                raise ValueError("評価用の回答が未定義です: " + ", ".join(missing))
            session.answer({k: case["answers"][k] for k in session.pending})
        row["requirement_ready"] = session.status == "ready"
        row["expected_status_met"] = session.status == case.get("expected_status", "ready")
        row["status"] = session.status
        if session.status == "ready":
            # Benchmark consent is explicit via CLI; no user check is persisted.
            result = session.approve(session.final_prompt())
            if session.engine == "python":
                agent = PythonAgent(runtime)
                row["python_generated"] = False
                gen_started = time.perf_counter()
                try:
                    package = agent.generate(result["spec"])
                finally:
                    calls = agent.client.calls
                    row["ai_attempts"] += sum(c["attempts"] for c in calls)
                    row["ai_retries"] += sum(max(0, c["attempts"] - 1) for c in calls) + max(0, len(calls) - 1)
                    row["generation_seconds"] = time.perf_counter() - gen_started
                row["python_generated"] = True
                if executable:
                    row["tests_passed"] = False
                    test_package(executable, result["spec"], package, package["tests"][0]["snapshot"])
                    row["tests_passed"] = True
    except Exception as error:
        row["error"] = type(error).__name__ + ": " + str(error)
    row["elapsed_seconds"] = time.perf_counter() - started
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("mock", "live"), default="mock")
    parser.add_argument("--config", type=Path, help="JSON array of provider/base_url/model/reasoning/timeout_seconds. API keys use environment variables.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--python", default="", help="Optional Windows Python for isolated synthetic tests")
    args = parser.parse_args()
    if args.mode == "live" and not args.config:
        parser.error("--mode live requires --config; no model result is inferred")
    configs = json.loads(args.config.read_text(encoding="utf-8")) if args.config else [
        {"provider": "local", "base_url": "http://127.0.0.1:1234/v1", "model": "scripted-mock", "timeout_seconds": 90}]
    rows = []
    for config in configs:
        runtime = deepcopy(config)
        if "api_key" in runtime:
            parser.error("Do not store API keys in benchmark configuration")
        runtime["api_key"] = os.environ.get("DEEPSEEK_API_KEY" if runtime["provider"] == "deepseek" else "ASSET_CHECKER_LOCAL_API_KEY", "local")
        for case in CASES:
            rows.append(evaluate(runtime, case, args.mode, args.python))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"mode": args.mode, "results": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(rows)} cases written ({args.mode}) to {args.output}")


if __name__ == "__main__":
    main()
