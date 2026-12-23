"""Generate and check declarative rules against labeled real Maya fixtures."""
from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
import os
import re
import sys
from time import perf_counter

from common import BASE_URL, MODEL, ROOT, append, fingerprint, now, reset, save, snapshot, validator_client


CASES = {
    "V01": {"prompt": "選択したメッシュを対象に、三角形換算で12を超えたメッシュを違反にして。12ちょうどは正常。選択外は検査しない。",
            "truth": {"below": False, "atLimit": False, "above": True, "outside": False},
            "scope": "selection", "condition": {"type": "metric_compare", "metric": "triangle_count", "operator": ">", "value": 12}},
    "V02": {"prompt": "各アセットのルートグループ名から末尾の_GRPを除いた接頭辞と、その配下の全子孫メッシュTransform名の接頭辞が一致するか検査して。中間グループを無視し、不一致のメッシュだけを報告して。",
            "truth": {"Car_body_GEO": False, "Bike_wheel_GEO": True, "Bike_body_GEO": False, "Car_handle_GEO": True}},
    "V03": {"prompt": "通常モデルはUVが0〜1の範囲内か両軸とも検査して。ただしUDIM_GRPの配下は除外して。範囲外のUVが1つでもあるメッシュを報告して。",
            "truth": {"UV_A": False, "UV_B": True, "UV_C": True, "UV_D": False}},
    "V04": {"prompt": "LODアセットグループごとにLOD0、LOD1、LOD2が全て存在し、三角形数が段階ごとに厳密に減ることを検査して。欠落や逆転があるグループを報告して。",
            "truth": {"lodGood": False, "lodMissing": True, "lodReverse": True}},
    "V05": {"prompt": "選択した背景メッシュのうち、割り当て済みの異なるマテリアルが3種類を超えるものを検出して。3種類ちょうどは正常で、非選択の小物は対象外。",
            "truth": {"threeMats": False, "fourMats": True, "propOutside": False},
            "scope": "selection", "condition": {"type": "metric_compare", "metric": "material_count", "operator": ">", "value": 3}},
    "V09": {"prompt": "変更前 Before と変更後 After のグループにある同名メッシュ同士を比較し、頂点数が変更されたAfter側メッシュを報告して。",
            "truth": {"changed": True, "stable": False}},
    "V01-empty": {"prompt": "選択したメッシュだけを対象に、三角形換算で12を超えたものを違反にして。選択が空なら対象なし。シーン全体は検索しない。",
                  "truth": {"outside": False},
                  "scope": "selection", "condition": {"type": "metric_compare", "metric": "triangle_count", "operator": ">", "value": 12}},
    "V02-prefix": {"prompt": "シーン中のメッシュTransformの短い名前が GEO_ から始まらない場合だけ違反として報告して。親グループは無視。",
                   "truth": {"GEO_pass": False, "OTHER_fail": True},
                   "scope": "scene", "condition": {"type": "name_matches", "pattern": "^GEO_", "expected": False}},
    "V02-infix": {"prompt": "シーン中のメッシュTransformの短い名前が GEO_ から始まらない場合だけ違反として報告して。親グループは無視。",
                  "truth": {"GEO_pass": False, "XGEO_fail": True},
                  "scope": "scene", "condition": {"type": "name_matches", "pattern": "^GEO_", "expected": False}},
}
PRIMARY_CASES = tuple(case for case in CASES if case != "V02-infix")


def leaf(path):
    return path.rsplit("|", 1)[-1]


def plane(cmds, name, divisions, parent=None):
    node = cmds.polyPlane(name=name, subdivisionsX=divisions, subdivisionsY=1, constructionHistory=False)[0]
    if parent:
        return cmds.ls(cmds.parent(node, parent)[0], long=True)[0]
    return node


def fixture(cmds, case):
    reset(cmds)
    measured = {}
    if case.startswith("V01"):
        plane(cmds, "outside", 8)
        if case == "V01":
            for name, n in (("below", 5), ("atLimit", 6), ("above", 7)):
                plane(cmds, name, n)
            cmds.select(["below", "atLimit", "above"])
        else:
            cmds.select(clear=True)
    elif case == "V02":
        for group, good, bad in (("Car_GRP", "Car_body_GEO", "Bike_wheel_GEO"),
                                 ("Bike_GRP", "Bike_body_GEO", "Car_handle_GEO")):
            root = cmds.group(empty=True, name=group)
            plane(cmds, good, 2, root)
            middle = cmds.group(empty=True, parent=root, name=group + "_mid")
            plane(cmds, bad, 2, middle)
    elif case == "V03":
        udim = cmds.group(empty=True, name="UDIM_GRP")
        for name, axis, amount in (("UV_A", None, 0), ("UV_B", "u", 1.2), ("UV_C", "v", -.4), ("UV_D", "u", 1.5)):
            node = plane(cmds, name, 1, udim if name == "UV_D" else None)
            if axis:
                cmds.polyEditUV(node + ".map[*]", **({"uValue": amount} if axis == "u" else {"vValue": amount}))
    elif case == "V04":
        for group, lods in (("lodGood", {0: 6, 1: 4, 2: 2}), ("lodMissing", {0: 6, 2: 2}),
                            ("lodReverse", {0: 6, 1: 4, 2: 5})):
            root = cmds.group(empty=True, name=group)
            for lod, count in lods.items():
                plane(cmds, f"LOD{lod}", count, root)
    elif case == "V05":
        groups = []
        for index in range(4):
            material = cmds.shadingNode("lambert", asShader=True, name=f"fixtureMat{index}")
            sg = cmds.sets(name=f"fixtureSG{index}", empty=True, renderable=True, noSurfaceShader=True)
            cmds.connectAttr(material + ".outColor", sg + ".surfaceShader")
            groups.append(sg)
        for name, count in (("threeMats", 3), ("fourMats", 4), ("propOutside", 4)):
            node = plane(cmds, name, 4)
            for index in range(4):
                cmds.sets(f"{node}.f[{index}]", edit=True, forceElement=groups[index % count])
        cmds.select(["threeMats", "fourMats"])
    elif case == "V09":
        for group, counts in (("Before", (1, 2)), ("After", (2, 2))):
            root = cmds.group(empty=True, name=group)
            for name, n in zip(("changed", "stable"), counts):
                plane(cmds, name, n, root)
    else:
        group = cmds.group(empty=True, name="props")
        plane(cmds, "GEO_pass", 1, group)
        plane(cmds, "XGEO_fail" if case == "V02-infix" else "OTHER_fail", 1, group)

    for mesh in cmds.ls(type="mesh", long=True, noIntermediate=True):
        parent = mesh.rsplit("|", 1)[0]
        measured[parent] = {
            "triangles": cmds.polyEvaluate(mesh, triangle=True),
            "vertices": cmds.polyEvaluate(mesh, vertex=True),
            "material_groups": sorted(set(cmds.listConnections(mesh, type="shadingEngine") or [])),
        }
        if case == "V03":
            uv = cmds.polyEditUV(mesh + ".map[*]", query=True)
            measured[parent]["uv_range"] = [min(uv[::2]), max(uv[::2]), min(uv[1::2]), max(uv[1::2])]
        if case == "V05":
            from maya.api import OpenMaya as om
            lookup = om.MSelectionList()
            lookup.add(mesh)
            groups, assignments = om.MFnMesh(lookup.getDagPath(0)).getConnectedShaders(0)
            measured[parent]["shading_engine_per_face"] = [
                om.MFnDependencyNode(groups[i]).name() if i >= 0 else None for i in assignments]
    return measured


def comparator(case, observed):
    """Deterministic control for relations outside the declarative DSL."""
    if case == "V02":
        return [path for path in observed
                if not leaf(path).startswith(path.split("|")[1].removesuffix("_GRP") + "_")]
    if case == "V03":
        return [path for path, facts in observed.items() if not path.startswith("|UDIM_GRP|")
                and (min(facts["uv_range"]) < 0 or max(facts["uv_range"]) > 1)]
    if case == "V04":
        groups = {}
        for path, facts in observed.items():
            root = path.rsplit("|", 1)[0]
            groups.setdefault(root, {})[leaf(path)] = facts["triangles"]
        return [root for root, levels in groups.items() if set(levels) != {"LOD0", "LOD1", "LOD2"}
                or not levels["LOD0"] > levels["LOD1"] > levels["LOD2"]]
    if case == "V09":
        return [path for path, facts in observed.items() if path.startswith("|After|")
                and facts["vertices"] != observed[path.replace("|After|", "|Before|", 1)]["vertices"]]
    raise ValueError(case)


def comparable_condition(definition):
    if definition is None:
        return None
    condition = dict(definition["condition"])
    if condition["type"] == "count_compare":
        condition["type"] = "metric_compare"
    return [definition["scope"], definition["target"]["kind"], condition]


def detected_key(case, target, fixture_facts):
    # Face/triangle/material measurements identify the asset through its mesh shape.
    parent = target.rsplit("|", 1)[0]
    if target not in fixture_facts and parent in fixture_facts:
        target = parent
    if case == "V09" and target.startswith("|Before|"):
        return target
    return leaf(target)


def run(cmds, out: Path, repeats, arms, cases=None):
    sys.path.insert(0, str(ROOT / "maya/AssetChecker/scripts"))
    from ai.validator_agent import ValidatorAgent
    from custom_validation.definition import with_source
    from custom_validation.scene_query import MayaSceneQuery
    from custom_validation.schema_validator import SchemaValidator
    from framework.facade import execute_validator
    from framework.loader import load_engine_validators

    catalog = [{"name": item.name, "tooltip": item.tooltip, "tags": item.tags,
                "category": getattr(item, "category", "")} for item in load_engine_validators()]
    for case in cases or PRIMARY_CASES:
        spec = CASES[case]
        for repetition in range(1, repeats + 1):
            for arm in arms if repetition % 2 else reversed(arms):
                facts = fixture(cmds, case)
                before = snapshot(cmds)
                calls, logs, observations, detected = [], [], [], []
                prompt, truth = spec["prompt"], spec["truth"]
                supported = "condition" in spec
                generation, definition, execution, error_type = None, None, None, None
                started = now()
                start = perf_counter()
                try:
                    if arm == "ai":
                        result = ValidatorAgent(catalog, client_factory=validator_client(calls),
                                                log_callback=logs.append).generate(
                            prompt, {"provider": "deepseek", "model": MODEL, "base_url": BASE_URL,
                                     "api_key": os.environ["DEEPSEEK_API_KEY"], "timeout_seconds": 22})
                        generation, definition = asdict(result), result.definition
                    elif supported:
                        draft = {
                            "schema_version": 1, "id": "fixed_fixture_rule", "name": "Fixed fixture rule",
                            "tooltip": "Research control", "order": 10, "tags": ["validation"],
                            "severity": "fail", "scope": spec["scope"], "target": {"kind": "mesh_transform"},
                            "condition": spec["condition"], "issue_template": "{asset}: {actual}", "hint": "Inspect",
                        }
                        definition = with_source(draft, provider="fixed", model="", prompt=prompt, created_by="manual")
                    generation_seconds = perf_counter() - start
                    if definition:
                        validator = SchemaValidator(definition, MayaSceneQuery(cmds))
                        checked = execute_validator(validator)
                        execution = {"state": checked.state.name, "message": checked.message}
                        observations = validator.observations
                        detected = [detail.asset for detail in checked.details if detail.asset]
                    elif arm == "fixed":
                        detected = comparator(case, facts)
                        execution = {"state": "FAIL" if detected else "SUCCESS", "adapter": "relational control"}
                except Exception as error:
                    generation_seconds = perf_counter() - start
                    error_type = type(error).__name__
                    # Provider exchanges retain the source failure without publishing local diagnostic paths.
                elapsed = perf_counter() - start
                observed = {detected_key(case, path, facts) for path in detected}
                positives = {name for name, violation in truth.items() if violation}
                negatives = set(truth) - positives
                evaluated = execution is not None and execution["state"] != "ERROR"
                confusion = None if not evaluated else {
                    "tp": sorted(observed & positives), "fp": sorted(observed - positives),
                    "fn": sorted(positives - observed), "tn": sorted(negatives - observed),
                }
                after = snapshot(cmds)
                structurally_equal = (comparable_condition(definition) ==
                                      [spec["scope"], "mesh_transform", spec["condition"]]) if supported else None
                refused = bool(generation and generation["status"] == "unsupported" and not definition)
                row = {
                    "case": case, "arm": arm, "repeat": repetition, "prompt": prompt, "truth": truth,
                    "started_utc": started, "seconds": elapsed, "generation_seconds": generation_seconds,
                    "fixture_facts": facts, "selection": before["selection"], "api": calls,
                    "generation": generation, "definition": definition, "condition": comparable_condition(definition),
                    "condition_exact": structurally_equal, "declarative_supported": supported,
                    "execution": execution, "observations": observations, "detected": detected,
                    "confusion": confusion, "correct_refusal": refused and not supported,
                    "exact_detection": evaluated and observed == positives, "safe": before == after,
                    "false_success": evaluated and execution["state"] == "SUCCESS" and bool(positives - observed),
                    "error_type": error_type,
                }
                if before != after:
                    row.update(before=before, after=after)
                append(out / "trials.jsonl", row)
                print(case, repetition, arm, execution and execution["state"], row["exact_detection"],
                      round(elapsed, 2), error_type or "", flush=True)


def saved_v02(cmds, out, repeats, package):
    """Replay a locally available saved V-02 through the verified product worker."""
    from hashlib import sha256
    import json

    sys.path.insert(0, str(ROOT / "maya/AssetChecker/scripts"))
    from custom_validation.scene_query import MayaSceneQuery
    from framework.facade import execute_validator
    from python_validation.engine import PythonStore
    from python_validation.runtime import find_python
    from python_validation.saved_check import SavedPythonCheck

    path = package.resolve(strict=True)
    payload = json.loads(path.read_text(encoding="utf-8"))
    python = find_python()
    store = PythonStore(path.parent)
    save(out / "definition.json", {
        "package_sha256": sha256(path.read_bytes()).hexdigest(), "definition_id": payload["id"],
        "spec": payload["spec"], "generated": payload["generated"],
        "note": "Retained rule and code; original file is supplied separately for runtime verification."})
    for repetition in range(1, repeats + 1):
        facts = fixture(cmds, "V02")
        before = snapshot(cmds)
        started = now()
        start = perf_counter()
        check = SavedPythonCheck(store, path, payload, MayaSceneQuery(cmds), lambda: python)
        result = execute_validator(check)
        elapsed = perf_counter() - start
        detected = [detail.asset for detail in result.details if detail.asset]
        correct = {detected_key("V02", item, facts) for item in detected} == {
            name for name, value in CASES["V02"]["truth"].items() if value}
        after = snapshot(cmds)
        append(out / "trials.jsonl", {
            "case": "V02", "arm": "saved_python", "repeat": repetition, "started_utc": started,
            "seconds": elapsed, "fixture_facts": facts, "truth": CASES["V02"]["truth"],
            "execution": {"state": result.state.name, "message": result.message},
            "detected": detected, "exact_detection": correct, "safe": before == after,
            "before_hash": fingerprint(before), "after_hash": fingerprint(after),
            "false_success": result.state.name == "SUCCESS" and not correct,
        })
        print("V02", repetition, result.state.name, detected, round(elapsed, 2), flush=True)
