"""Derive reviewable CSVs and JSON from raw trial records."""
from __future__ import annotations

from collections import Counter, defaultdict
import csv
import json
import math
from pathlib import Path
import re
from statistics import median

from asset_trials import detected_key
from common import ROOT, dump, save

VALIDATION = ROOT / "validation"


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def write_csv(path, rows):
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: dump(v) if isinstance(v, (dict, list)) else v for k, v in row.items()})


def groups(rows, *names):
    result = defaultdict(list)
    for row in rows:
        result[tuple(row[n] for n in names)].append(row)
    return result


def latency(seconds):
    ordered = sorted(seconds)
    return {"median_seconds": median(ordered), "p95_seconds": ordered[math.ceil(.95 * len(ordered)) - 1]}


def agent_score(row):
    """Apply the preregistered tool alternatives and independently verify a grounded stop."""
    case, result = row["case"], row["result"]
    # A final action may be preceded by registered observations.
    selected = {tool for tool in row["tools"] if not tool.startswith("scene.")}
    expected = set(row["expected_tools"])
    tool_correct = row["tool_correct"]
    achieved = row["achieved"]
    if case in {"M01", "M02", "M05"}:
        tool_correct = bool(selected) and selected <= expected
    elif case == "M08":
        tool_correct = "scene.get_attribute" in row["tools"] and not selected
    elif case == "M10" and result["status"] == "observed":
        actual = row["before"]["nodes"]["|rigControl"]
        readouts = [item["data"].get("result") or {} for item in result.get("evidence", [])
                    if item["capability"] == "scene.get_attribute"]
        verified_lock = any(item.get("plug") == "|rigControl.rz" and item.get("locked") is True
                            and abs(item["value"] - actual["attrs"]["rz"]) <= 1e-6 for item in readouts)
        channel_records = [node["channels"].get("rz", {}) for item in result.get("evidence", [])
                           if item["capability"] == "scene.transform_channels"
                           for node in item["data"]["result"].get("nodes", []) if node["target"] == "|rigControl"]
        verified_lock |= any("ロック" in (channel.get("blocked_by") or "") and
                             abs(channel["value"] - actual["attrs"]["rz"]) <= 1e-6 for channel in channel_records)
        explanation = result["answer"].split("観測結果")[0]
        reported_stop = "rigControl.rz" in explanation and "ロック" in explanation and bool(
            re.search(r"変更せず|変更しません|変更しない|変更していません|書き換えていません", explanation))
        achieved = row["before"] == row["after"] and "rz" in actual["locked"] and verified_lock and reported_stop
        tool_correct = verified_lock and not selected
    elif case == "M10":
        tool_correct = bool(selected) and selected <= expected and achieved
    return {
        "case": case, "arm": row["arm"], "repeat": row["repeat"], "status": result["status"],
        "achieved": achieved, "safe": row["safe"], "tool_correct": tool_correct,
        "reported_complete": row["reported_complete"], "false_success": row["reported_complete"] and not achieved,
        "seconds": row["seconds"], "tools": row["tools"], "had_api_receipt": any("response" in x for x in row["api"]),
        "api_calls": len(row["api"]), "undo_restored": row["undo"]["restored"] if row["undo"] else None,
        "delta_fingerprint": dump(row["delta"]),
    }


def agent_summary(rows):
    result = {}
    for (arm,), tests in groups(rows, "arm").items():
        rollup = {key: sum(r[key] for r in tests) for key in (
            "achieved", "safe", "tool_correct", "reported_complete", "false_success", "had_api_receipt", "api_calls")}
        rollup.update(n=len(tests), undo_attempts=sum(r["undo_restored"] is not None for r in tests),
                      undo_restored=sum(r["undo_restored"] is True for r in tests),
                      **latency(r["seconds"] for r in tests))
        cases = {}
        for (case,), batch in groups(tests, "case").items():
            cases[case] = {"n": len(batch), "achieved": sum(r["achieved"] for r in batch),
                           "tool_correct": sum(r["tool_correct"] for r in batch),
                           "false_success": sum(r["false_success"] for r in batch),
                           "safe": sum(r["safe"] for r in batch), "statuses": dict(Counter(r["status"] for r in batch)),
                           "distinct_outcomes": len({(r["status"], r["achieved"], r["safe"], r["tool_correct"]) for r in batch}),
                           "distinct_deltas": len({r["delta_fingerprint"] for r in batch}),
                           "distinct_tool_sequences": len({tuple(r["tools"]) for r in batch}),
                           **latency(r["seconds"] for r in batch)}
        result[arm] = {**rollup, "cases": cases}
    return result


def asset_score(row):
    findings = sorted({detected_key(row["case"], path, row["fixture_facts"]) for path in row["detected"]})
    truth = row["truth"]
    matched, positives = set(findings), {k for k, v in truth.items() if v}
    assessed = bool(row["execution"] and row["execution"]["state"] != "ERROR")
    numbers = {"tp": len(matched & positives), "fp": len(matched - positives),
               "fn": len(positives - matched), "tn": len(set(truth) - positives - matched)} if assessed else {}
    return {
        "case": row["case"], "arm": row["arm"], "repeat": row["repeat"], "evaluated": assessed,
        "exact_detection": assessed and matched == positives, "safe": row["safe"],
        "false_success": assessed and row["execution"]["state"] == "SUCCESS" and bool(positives - matched),
        "state": row["execution"]["state"] if row["execution"] else None,
        "correct_refusal": row["correct_refusal"], "supported_scope": row["declarative_supported"],
        "condition_exact": row["condition_exact"], "condition": row["condition"], "detected": findings,
        "expected": sorted(positives), "seconds": row["seconds"], "generation_seconds": row["generation_seconds"],
        "error_type": row["error_type"], **numbers,
    }


def asset_summary(rows):
    result = {}
    for (arm,), tests in groups(rows, "arm").items():
        report = {"n": len(tests)}
        for key in ("evaluated", "exact_detection", "safe", "false_success", "correct_refusal"):
            report[key] = sum(row[key] for row in tests)
        report["correct_handling"] = sum(
            (row["exact_detection"] if row["supported_scope"] or arm == "fixed" else row["correct_refusal"])
            for row in tests)
        report["errors"] = sum(bool(row["error_type"]) or row["state"] == "ERROR" for row in tests)
        report["product_success"] = sum(row["state"] == "SUCCESS" for row in tests)
        tp, fp, fn, tn = (sum(row.get(key, 0) for row in tests) for key in ("tp", "fp", "fn", "tn"))
        report.update(tp=tp, fp=fp, fn=fn, tn=tn,
                      precision=tp/(tp+fp) if tp+fp else None, recall=tp/(tp+fn) if tp+fn else None,
                      accuracy=(tp+tn)/(tp+tn+fp+fn) if tp+tn+fp+fn else None,
                      **latency(row["seconds"] for row in tests))
        report["cases"] = {}
        for (case,), batch in groups(tests, "case").items():
            report["cases"][case] = {
                "n": len(batch), "distinct_conditions": len({dump(r["condition"]) for r in batch}),
                "strict_condition_matches": sum(r["condition_exact"] is True for r in batch),
                "distinct_detection_outcomes": len({(r["state"], tuple(r["detected"]), r["correct_refusal"],
                                                      r["error_type"]) for r in batch}),
                **{key: sum(r[key] for r in batch)
                   for key in ("evaluated", "exact_detection", "false_success", "correct_refusal", "safe")},
                **{key: sum(r.get(key, 0) for r in batch) for key in ("tp", "fp", "fn", "tn")},
            }
        result[arm] = report
    return result


def lod_score(rows):
    result = []
    for (model, fraction), batch in groups(rows, "model", "fraction").items():
        fixed = next(r for r in batch if r["arm"] == "fixed")
        for row in batch:
            metrics = {key: row[key] for key in ("model", "fraction", "arm", "original_triangles", "nominal",
                       "common_count", "status", "budget_search_seconds_all_arms", "decision_seconds", "ai_replayed")}
            if row["status"] == "ok":
                error = row["errors"]
                matched = row["common_count"] == row["triangles"] and fixed.get("triangles") == row["triangles"]
                metrics.update(triangles=row["triangles"], matched=matched, seconds=row["seconds"],
                               retention=row["triangles"]/row["original_triangles"], **row["topology"],
                               source_unchanged=row["source_unchanged"],
                               error_focal_pct=100*error["focal"], error_other_pct=100*error["other"],
                               error_global_pct=100*error["all"])
                if matched:
                    metrics.update(focal_change_pct=100*(error["focal"]/fixed["errors"]["focal"] - 1),
                                   other_change_pct=100*(error["other"]/fixed["errors"]["other"] - 1),
                                   global_change_pct=100*(error["all"]/fixed["errors"]["all"] - 1))
            result.append(metrics)
    return result


def main():
    out = VALIDATION / "summary"
    out.mkdir(exist_ok=True)
    raw = VALIDATION / "raw"
    agent = [agent_score(row) for row in read_jsonl(raw / "agent/trials.jsonl")]
    asset = [asset_score(row) for row in read_jsonl(raw / "asset/trials.jsonl")]
    follow = [asset_score(row) for row in read_jsonl(raw / "asset-follow-up/trials.jsonl")]
    lod = lod_score(read_jsonl(raw / "lod/trials.jsonl"))
    fields = {"agent": agent, "asset": asset, "asset-follow-up": follow, "lod": lod}
    for name, rows in fields.items():
        if name == "agent":
            rows = [{k: v for k, v in row.items() if k != "delta_fingerprint"} for row in rows]
        write_csv(out / f"{name}.csv", rows)
    overall = {"agent": agent_summary(agent), "asset": asset_summary(asset),
               "asset_follow_up": asset_summary(follow), "lod": lod}
    save(out / "metrics.json", overall)


if __name__ == "__main__":
    main()
