"""Check published records, known denominators, and matched LOD outputs."""
from collections import Counter
import json
import re

from agent_trials import CASES as AGENT_CASES
from asset_trials import PRIMARY_CASES
from common import fingerprint, text_file_sha256
from summarize import (
    VALIDATION, agent_score, agent_summary, asset_score, asset_summary, groups, lod_score, read_jsonl,
)


def validate_inference(rows, *, expected_model=None):
    received = 0
    for row in rows:
        for call in row["api"]:
            assert "messages" in call["request"]
            assert call["request"]["thinking"] == {"type": "disabled"}
            if response := call.get("response"):
                assert response["choices"]
                if expected_model:
                    assert response["model"] == expected_model
                received += 1
    return received


def repeated(rows, cases, repetitions, arms):
    actual = Counter((row["case"], row["repeat"], row["arm"]) for row in rows)
    expected = {(case, repetition, arm): 1 for case in cases for repetition in range(1, repetitions+1) for arm in arms}
    assert actual == expected


def geometry(raw, records):
    attempts = groups(read_jsonl(raw / "lod/attempts.jsonl"), "model", "fraction", "arm")
    for (model, fraction), batch in groups(records, "model", "fraction").items():
        model_path = raw / "lod" / model
        original = json.loads((model_path / "source.json").read_text(encoding="utf-8"))
        conditions = json.loads((model_path / "conditions.json").read_text(encoding="utf-8"))
        verts, triangles = original["vertices"], original["triangles"]
        assert original["hash"] == fingerprint([verts, triangles])
        assert len(original["vertex_regions"]) == len(verts)
        assert validate_inference([conditions["decisions"]["ai"]], expected_model="deepseek-flash") == 1
        assert {r["arm"] for r in batch} in ({"ai", "fixed", "human"}, {"ai", "fixed", "human", "intent_rule"})
        active = [r for r in batch if r["status"] == "ok"]
        assert len(active) == 3
        counts = {r["triangles"] for r in active}
        assert len(counts) == 1
        shared = counts.pop()
        for row in active:
            assert row["original_triangles"] == len(triangles)
            assert row["common_count"] == shared and abs(shared - row["nominal"]) <= row["tolerance"]
            assert row["source_unchanged"]
            assert len(json.loads((raw / "lod" / row["mesh"]).read_text(encoding="utf-8"))["triangles"]) == shared
            assert any(r.get("triangles") == shared for r in attempts[(model, fraction, row["arm"])])
        assert len({fingerprint(r["receipt"]["applied_flags"]) for r in active}) == 1


def check_assets():
    for folder, count in (("images", 6), ("graphs", 3)):
        files = list((VALIDATION / folder).glob("*.png"))
        assert len(files) == count
        for path in files:
            assert path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    for md in VALIDATION.rglob("*.md"):
        for target in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", md.read_text(encoding="utf-8")):
            if not target.startswith(("https://", "http://")):
                assert (md.parent / target).exists(), (md, target)


def main():
    raw = VALIDATION / "raw"
    agent = read_jsonl(raw / "agent/trials.jsonl")
    asset = read_jsonl(raw / "asset/trials.jsonl")
    follow = read_jsonl(raw / "asset-follow-up/trials.jsonl")
    v02_saved = read_jsonl(raw / "asset-saved-v02/trials.jsonl")
    diagnostic = read_jsonl(raw / "asset-material-diagnostic/trials.jsonl")
    lod = read_jsonl(raw / "lod/trials.jsonl")
    repeated(agent, AGENT_CASES, 5, ("ai", "fixed"))
    repeated(asset, PRIMARY_CASES, 5, ("ai", "fixed"))
    repeated(follow, ("V02-infix",), 5, ("ai", "fixed"))
    repeated(v02_saved, ("V02",), 5, ("saved_python",))
    repeated(diagnostic, ("V05",), 1, ("fixed",))
    assert validate_inference(agent, expected_model="deepseek-flash") >= 45
    assert validate_inference(asset, expected_model="deepseek-flash") >= 40
    assert validate_inference(follow, expected_model="deepseek-flash") >= 5
    assert len(lod) >= 18 and len(groups(lod, "model", "fraction")) == 6
    geometry(raw, lod)
    protocol_sha = text_file_sha256(VALIDATION / "protocol.md")
    for environment in raw.glob("*/environment.json"):
        data = json.loads(environment.read_text(encoding="utf-8"))
        assert data["maya_version"] == "2026" and data["experiment_protocol_sha256"] == protocol_sha
    published = json.loads((VALIDATION / "summary/metrics.json").read_text(encoding="utf-8"))
    assert published["agent"] == agent_summary([agent_score(row) for row in agent])
    assert published["asset"] == asset_summary([asset_score(row) for row in asset])
    assert published["asset_follow_up"] == asset_summary([asset_score(row) for row in follow])
    assert published["lod"] == lod_score(lod)
    check_assets()
    print(f"Verified {len(agent)} MayaAgent, {len(asset)} AssetChecker, "
          f"{len(follow)} follow-up, {len(v02_saved)} saved-V02, {len(diagnostic)} diagnostic, "
          f"and {sum(row['status']=='ok' for row in lod)} matched LOD outputs.")


if __name__ == "__main__":
    main()
