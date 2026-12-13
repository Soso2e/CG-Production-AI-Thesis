"""Run the real-human LOD experiment in Maya Standalone with a loopback AI server."""
import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import statistics
import subprocess
import sys
import time

from benchmark_importance_control_maya import centroid, digest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "maya"))

from ai_lod_generator.scripts.ai.lm_studio_client import LMStudioClient

SOURCE = "|humanBody"
PRESET = "third_person_character"
REDUCER = "semantic_quad_poly_reduce"
RATIOS = {1: .5, 2: .25, 3: .1}
PROTECTION = dict.fromkeys(("border", "uv_border", "material_border", "hard_edge", "crease_edge", "topology"), True)
RULE = {"evaluation_mode": "rule_based", "use_vlm": False}
PROMPTS = {
    "E01": "LODを生成する。特定部位の優先指定なし。",
    "E02": "会話シーン用。顔の形状（目・鼻・口・頬）と表情に必要な輪郭を最優先で保持してください。",
    "E03": "手元の演技用。左右の手と手指の形状、指先と指の間の輪郭を最優先で保持してください。",
    "E04": "LODを生成する。特定部位の優先指定なし。",
    "E05": "LODを生成する。特定部位の優先指定なし。",
}
ROI = ("face", "head_other", "torso", "left_arm", "right_arm", "left_hand", "right_hand", "left_leg", "right_leg")
PINS = (
    ("nose", "face", "center", (0, 168, 13)),
    ("left thumb", "hand", "left", (41, 85, 9)),
    ("right knee", "leg", "right", (-11, 54, 6)),
)


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def label_point(point):
    """Boundaries manually fitted to front/side wire views of this one scene."""
    x, y, z = point
    side = "left_" if x >= 0 else "right_"
    x = abs(x)
    if y >= 157.5:
        if 159 <= y <= 176.5 and z >= 3.25 and x < 7.3:
            return "face"
        return "head_other"
    if 72 <= y <= 151 and x > 17.7 + .0008 * (y - 130) ** 2:
        if y < 95.5 + .35 * (x - 43):
            return side + "hand"
        return side + "arm"
    if y < 84 + .15 * x:
        return side + "leg"
    return "torso"


def anatomy(label):
    if label == "head_other":
        return "head", "center"
    for side in ("left", "right"):
        if label.startswith(side + "_"):
            return label.split("_", 1)[1], side
    return label, "center"


def calculated_category(category):
    return {"finger": "hand", "foot": "leg", "pelvis": "torso", "neck": "head"}.get(category, category)


class RecordedClient(LMStudioClient):
    def __init__(self, url, directory):
        super().__init__(url, timeout_seconds=120)
        self.directory = directory
        self.calls = []

    def _request_json(self, method, path, payload=None):
        from ai_lod_generator.scripts.semantic.part_labeler import redact_messages
        started = time.perf_counter()
        row = {"method": method, "path": path}
        if payload is not None:
            row["request"] = dict(payload, messages=redact_messages(payload.get("messages", []), "region-sheet.png"))
        try:
            response = super()._request_json(method, path, payload)
            row["response"] = response
            return response
        except Exception as exc:
            row["error"] = str(exc)
            raise
        finally:
            row["seconds"] = time.perf_counter() - started
            self.calls.append(row)
            save(self.directory / "http.json", self.calls)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--port", type=int, default=12467)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--budget-only", action="store_true", help="Measure the missing Strict and Quality First 10%% cases")
    parser.add_argument("--reducers-only", action="store_true", help="Compare the four other reducers with the same preset")
    parser.add_argument("--match-from", type=Path, help="Replay recorded 25%% weights with a common reducer target")
    parser.add_argument("--calibrate", action="store_true", help="Adjust the replay request to match the baseline actual count")
    parser.add_argument("--recognition-only", action="store_true", help="Run the three recognition inputs without generating LODs")
    args = parser.parse_args()
    import maya.standalone
    maya.standalone.initialize()
    try:
        run(args)
    finally:
        maya.standalone.uninitialize()


def run(args):
    from maya import cmds
    from maya.api import OpenMaya as om
    from ai_lod_generator.scripts import production_workflow, region_metrics, source_observation, workflow_state
    from ai_lod_generator.scripts.reducers import maya_poly_reduce, maya_semantic_qem
    from ai_lod_generator.scripts.semantic import contract, landmarks, part_labeler, part_render, part_workflow, workflow

    p = args.output.resolve()
    cmds.file(str(args.scene), open=True, force=True, executeScriptNodes=False, loadReferenceDepth="none", prompt=False)
    data = part_workflow.mesh_data(SOURCE)
    vertices, polygons = data["vertices"], data["polygons"]
    centers = [centroid(vertices, face) for face in polygons]
    truth = [label_point(point) for point in centers]
    face_ids = {label: [i for i, value in enumerate(truth) if value == label] for label in ROI}
    source_tris = {label: sum(len(polygons[i]) - 2 for i in ids) for label, ids in face_ids.items()}
    assert all(source_tris.values())
    frame = part_render.world_frame(vertices, part_workflow.scene_up_axis())
    gt = part_render.region_sheet(vertices, polygons, frame, truth, list(ROI), size=384)
    p.mkdir(parents=True, exist_ok=True)
    (p / "ground-truth.png").write_bytes(gt["png"])
    source_observed = source_observation.observe(SOURCE)
    tool_version = json.loads((ROOT / "maya/ai_lod_generator/tool_info.json").read_text())["version"]
    with args.scene.open("rb") as scene_file:
        scene_digest = hashlib.file_digest(scene_file, "sha256").hexdigest()
    save(p / "protocol.json", {
        "scene": str(args.scene), "scene_sha256": scene_digest, "source": SOURCE, "source_stamp": source_observed["stamp"],
        "mesh_sha256": digest([vertices, polygons]), "topology_stamp": data["stamp"],
        "maya": cmds.about(installedVersion=True), "python": sys.version, "tool_version": tool_version,
        "git": subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip(),
        "start": datetime.now().astimezone().isoformat(), "model": args.model, "temperature": 0,
        "ratios": RATIOS, "preset": PRESET, "reducer": REDUCER, "preserve": PROTECTION, "policy": "balanced",
        "prompts": PROMPTS, "repeats": args.repeats, "triangle_match_tolerance": .005,
        "annotation": "Single analyst, visually defined XYZ boundaries, centroid membership and mirrored anatomy; no AI outputs consulted.",
        "manual": "Apply uniform absolute Combined=1 on the reference ROI only; all other faces unchanged.",
        "face_ids": face_ids, "source_triangles_by_roi": source_tris, "ground_truth_legend": gt["legend"],
        "ground_truth_colours": gt["colours"], "pins": PINS,
    })
    src_fn = region_metrics._mesh(SOURCE)
    # Fixed deterministic samples per ROI, evaluated on the candidate surface.
    src_world = src_fn.getPoints(om.MSpace.kWorld)
    samples = {key: [
        om.MPoint(*centroid(src_world, polygons[i])) for i in ids[::max(1, math.ceil(len(ids) / 128))]
    ] for key, ids in face_ids.items()}

    def measure(node, mapping):
        shape = maya_semantic_qem.extract_mesh(node)
        cand = region_metrics._mesh(node)
        counts = Counter()
        candidate_world = cand.getPoints(om.MSpace.kWorld)
        for face in shape["faces"]:
            _, source_f = src_fn.getClosestPoint(om.MPoint(*centroid(candidate_world, face)), om.MSpace.kWorld)
            counts[truth[source_f]] += 1
        rois = {}
        for key, points in samples.items():
            errors = sorted(region_metrics._distance(point, cand) for point in points)
            vertex_ids = sorted({v for i in face_ids[key] for v in polygons[i]})
            rois[key] = {
                "source_triangles": source_tris[key], "triangles": counts[key],
                "retention": counts[key] / source_tris[key], "samples": len(errors),
                "mean": statistics.fmean(errors), "p95": errors[math.ceil(.95 * len(errors)) - 1], "max": errors[-1],
                "reducer_mean_weight": statistics.fmean(mapping[v] for v in vertex_ids) if mapping else None,
            }
        assert sum(counts.values()) == len(shape["faces"])
        return {"actual_triangles": len(shape["faces"]), "mesh_sha256": digest([shape["vertices"], shape["faces"]]),
                "weights_sha256": digest(mapping), "weights_count": len(mapping),
                "surface": region_metrics.surface_pair(SOURCE, node), "roi": rois}

    if args.match_from:
        from ai_lod_generator.scripts import importance_evidence

        previous = json.loads((args.match_from / "lod-results.json").read_text(encoding="utf-8"))
        old_protocol = json.loads((args.match_from / "protocol.json").read_text(encoding="utf-8"))
        assert Path(old_protocol["scene"]).resolve() == args.scene.resolve()
        assert old_protocol.get("scene_sha256", scene_digest) == scene_digest
        assert old_protocol["mesh_sha256"] == digest([vertices, polygons])
        assert old_protocol["topology_stamp"] == data["stamp"]
        source_buffers = part_render.render_views(vertices, polygons, frame, importance_evidence.VIEWS,
                                                   importance_evidence.SIZE)
        baseline_actual = next(case["actual_triangles"] for case in previous
                               if case["ratio"] == .25 and case["experiment"] == "E01")
        source_total = sum(source_tris.values())
        tolerance = round(.0025 * source_total)
        matched = []
        for case in previous:
            if case["ratio"] != .25:
                continue
            stem = f"{case['experiment']}-r{case['trial']}"
            evidence_path = Path(case["evidence"]["path"]) / "1"
            saved = json.loads((evidence_path / f"{REDUCER}-lod2.json").read_text(encoding="utf-8"))
            reducer = saved["reducer"]
            values = reducer["input_vertex_weights"]
            assert digest(values) == case["weights_sha256"] and len(values) == len(vertices)
            requested = round(source_total * .25)
            attempts, candidates = [], []
            for _ in range(12 if args.calibrate else 1):
                node = cmds.duplicate(SOURCE, returnRootsOnly=True)[0]
                fixed = maya_poly_reduce.reduce_mesh(
                    node, requested / source_total, PROTECTION, keep_quads_weight=reducer["keep_quads_weight"],
                    vertex_weights=values, vertex_weight_coefficient=reducer["vertex_weight_coefficient"])
                actual = cmds.polyEvaluate(node, triangle=True)
                candidates.append((node, fixed))
                attempts.append({"requested": requested, "actual": actual, "flags": fixed["applied_flags"],
                                 "fallback_count": fixed["fallback_count"]})
                error = baseline_actual - actual
                if abs(error) <= tolerance:
                    break
                lower = max((a["requested"] for a in attempts if a["actual"] < baseline_actual), default=0)
                upper = min((a["requested"] for a in attempts if a["actual"] > baseline_actual), default=source_total)
                if lower and upper < source_total and lower < upper:
                    if upper - lower <= 1:
                        break
                    requested = (lower + upper) // 2
                else:
                    requested = max(4, min(source_total - 1, requested + error))
                if any(attempt["requested"] == requested for attempt in attempts):
                    break
            best = min(range(len(candidates)), key=lambda i: abs(attempts[i]["actual"] - baseline_actual))
            node, fixed = candidates[best]
            row = measure(node, values)
            candidate = part_workflow.mesh_data(node)
            # Use the exact views, source span and dimensions of the production evidence.
            buffers = part_render.render_views(candidate["vertices"], candidate["polygons"], frame,
                                               importance_evidence.VIEWS, importance_evidence.SIZE,
                                               span=source_buffers[0]["span"])
            importance_evidence._mesh_images(p, stem, buffers)
            save(p / f"{stem}-mesh.json", candidate)
            row.update(experiment=case["experiment"], trial=case["trial"], original_report=case["report"],
                       original_triangles=case["actual_triangles"], applied_flags=fixed["applied_flags"],
                       fallback_count=fixed["fallback_count"], target_triangles=round(source_total * .25),
                       actual_comparison_target=baseline_actual, tolerance_triangles=tolerance,
                       calibrated=args.calibrate, accepted=abs(row["actual_triangles"] - baseline_actual) <= tolerance,
                       chosen_attempt=best, attempts=attempts)
            matched.append(row)
            save(p / "matched-results.json", matched)
            print("matched", stem, row["actual_triangles"], flush=True)
            cmds.delete([candidate for candidate, _ in candidates])
        assert source_observation.observe(SOURCE)["stamp"] == source_observed["stamp"]
        return

    baseline = workflow.generate_semantic_map(SOURCE, PROMPTS["E01"], PRESET, RULE, tool_version=tool_version,
                                              image_sink=lambda *_: "baseline")
    base_doc = baseline["region_contract"]
    rid = [region["region_id"] for region in contract.partition_regions(base_doc)]
    url = f"http://127.0.0.1:{args.port}/v1"
    ai = dict(RULE, evaluation_mode="ai_assisted", use_vlm=True, base_url=url, planner_model=args.model,
              vision_model=args.model, temperature=0, timeout_seconds=120, max_retry_rounds=0)
    ai_map_runs = []
    lod_rows = []

    def produce(experiment, trial, semantic, setup_seconds, policy="balanced", levels=(1, 2, 3), method=REDUCER):
        tag = f"{experiment}-r{trial}" if policy == "balanced" else policy
        if method != REDUCER:
            tag = method
        settings = {"ai": RULE, "remaining_ratios": RATIOS, "reducer_mode": method, "preserve": PROTECTION,
                    "optimization_policy": policy, "workflow_capture_previews": False,
                    "enable_quality_feedback": False}
        state = workflow_state.WorkflowState()
        intent = PROMPTS[experiment]
        basis = workflow_state.map_basis(source_observed["stamp"], intent, PRESET, settings)
        state.update([source_observed], intent, PRESET, settings, {SOURCE: {"basis": basis, "report": semantic}})
        state.approve()
        started = time.perf_counter()
        out = production_workflow.generate(state, settings, levels=levels, tool_version=tool_version,
                                           run_context={"run_id": tag, "run_code": tag, "report_dir": p / "lod"})
        seconds = time.perf_counter() - started
        if not out.get("meshes"):
            raise RuntimeError(f"Maya generated no mesh: {out.get('errors')}")
        mesh = out["meshes"][0]
        manifest = {"ai_parts": semantic["region_contract"]["ai"], "importance_info": semantic.get("importance_info"),
                    "approval": out["approval"], "run_report": out.get("run_report_path"),
                    "evidence": out.get("importance_evidence"), "report_error": out.get("run_report_error")}
        save(p / tag / "map-status.json", manifest)
        for lod in mesh["lods"]:
            node = lod["selected_node"]
            mapping = (lod.get("reducer") or {}).get("input_vertex_weights") or []
            row = {
                "experiment": experiment, "trial": trial, "ratio": RATIOS[lod["level"]], "prompt": intent, "policy": policy,
                "method": method, "target_triangles": round(sum(source_tris.values()) * RATIOS[lod["level"]]),
                "source_unchanged": source_observation.observe(SOURCE)["stamp"] == source_observed["stamp"],
                "map_setup_seconds": setup_seconds,
                "generation_and_evidence_seconds_all_levels": seconds, "warnings": lod["quality_warnings"],
                "ai_parts": {k: manifest["ai_parts"].get(k) for k in ("mode", "status", "model", "reason")},
                "ai_importance": {k: (manifest["importance_info"] or {}).get(k) for k in ("mode", "model", "policy_reason")},
                "numeric": lod["selected_metrics"].get("numeric"),
                "region_evaluation": lod.get("region_evaluation"), "report": manifest["run_report"],
                "evidence": manifest["evidence"], **measure(node, mapping),
            }
            assert row["source_unchanged"]
            lod_rows.append(row)
            print(tag, row["ratio"], row["actual_triangles"], row["ai_parts"]["mode"], row["ai_importance"]["mode"], flush=True)
        save(p / "lod-results.json", lod_rows)
        cmds.delete(mesh["output_group"])

    if args.budget_only:
        for policy in ("strict", "quality_first"):
            produce("E01", 1, baseline, None, policy=policy, levels=(3,))
        return

    if args.reducers_only:
        for method in ("maya_poly_reduce", "standard_qem", "semantic_qem", "semantic_edge_loop_quad"):
            produce("E01", 1, baseline, None, method=method)
        return

    if not args.recognition_only:
        produce("E01", 1, baseline, None)
        for trial in range(1, args.repeats + 1):
            for e in ("E02", "E03"):
                tag = f"{e}-r{trial}"
                folder = p / tag
                folder.mkdir(exist_ok=True)
                client = RecordedClient(url, folder)

                def save_sheet(png, _):
                    (folder / "region-sheet.png").write_bytes(png)
                    return str(folder / "region-sheet.png")

                started = time.perf_counter()
                report = workflow.generate_semantic_map(SOURCE, PROMPTS[e], PRESET, ai, client=client,
                                                        tool_version=tool_version, image_sink=save_sheet)
                setup_elapsed = time.perf_counter() - started
                ai_map_runs.append((tag, report["region_contract"]))
                produce(e, trial, report, setup_elapsed)
            if trial == 1:
                for e, labels in (("E04", ("face",)), ("E05", ("left_hand", "right_hand"))):
                    started = time.perf_counter()
                    manual = workflow.apply_manual_override(deepcopy(baseline), "combined",
                                                             [i for key in labels for i in face_ids[key]], 1.0)
                    produce(e, 1, manual, time.perf_counter() - started)

    landmark_spec = []
    # Compute per-pixel face IDs once to place the points over the visible triangle.
    front = part_render.render_views(vertices, polygons, frame, ("pca_front",), size=384)[0]
    for name, category, side, point in PINS:
        index = min(range(len(centers)), key=lambda i: math.dist(centers[i], point))
        visible = [idx for idx, face in enumerate(front["face_ids"]) if face == index]
        if not visible:
            pixel = min((idx for idx, f in enumerate(front["face_ids"]) if f >= 0),
                        key=lambda idx: math.dist(centers[front["face_ids"][idx]], point))
        else:
            pixel = visible[len(visible) // 2]
        landmark_spec.append({"label": name, "category": category, "side": side, "view": "pca_front",
                              "x": pixel % 384, "y": pixel // 384,
                              "face_id": front["face_ids"][pixel]})
    pins = landmarks.attach_landmarks_to_regions(landmark_spec, base_doc["face_region"], rid)
    plain = part_render.region_sheet(vertices, polygons, frame, base_doc["face_region"], rid, size=384)
    marked = part_render.region_sheet(vertices, polygons, frame, base_doc["face_region"], rid, size=384,
                                     markers_by_view=landmarks.markers_by_view(pins))
    (p / "recognition-unmarked.png").write_bytes(plain["png"])
    (p / "recognition-landmarks.png").write_bytes(marked["png"])
    save(p / "recognition-protocol.json", {
        "landmarks": pins, "view_order": plain["views"], "region_legend": plain["legend"],
        "partition_face_region": base_doc["face_region"], "region_purity_threshold": .75,
        "category_equivalences": {"finger": "hand", "foot": "leg", "pelvis": "torso", "neck": "head"},
        "face_requires_face": True, "side_expected_for": ["arm", "hand", "leg"],
    })

    recognition = []
    pinned = {pin["region_id"] for pin in pins}

    def assess(mode, trial, doc):
        rows = []
        for region in contract.partition_regions(doc):
            sem = region["semantic"]
            region_id = region["region_id"]
            counts = Counter(anatomy(truth[f]) for f in region["face_indices"])
            (expected, side), n = counts.most_common(1)[0]
            purity = n / sum(counts.values())
            pred = calculated_category(contract.effective_category(sem))
            rows.append({"region_id": region_id, "faces": sum(counts.values()), "purity": purity,
                         "expected": expected, "side": side, "anchored": region_id in pinned,
                         "roi_faces": {f"{s}:{c}": k for (c, s), k in counts.items()},
                         "semantic": sem, "effective": pred,
                         "category_outcome": "mixed" if purity < .75 else "unknown" if pred == "unknown"
                         else "correct" if expected == pred else "incorrect",
                         "side_correct": sem["side"] == side if purity >= .75 and side != "center" and pred == expected else None})
        recognition.append({"condition": mode, "trial": trial, "ai": doc["ai"], "rows": rows,
                            "outcomes": Counter(row["category_outcome"] for row in rows)})
        save(p / "recognition-results.json", recognition)
        print(mode, trial, recognition[-1]["outcomes"], flush=True)

    assess("rule", 1, base_doc)
    for tag, doc in ai_map_runs:
        assess(tag, 1, doc)
    for trial in range(1, args.repeats + 1):
        for mode, sheet in (("geometry", None), ("image_geometry", plain), ("landmarks_image_geometry", marked)):
            doc = deepcopy(base_doc)
            if mode == "landmarks_image_geometry":
                doc["user_landmarks"] = pins
            folder = p / f"recognition-{mode}-r{trial}"
            client = RecordedClient(url, folder)
            part_labeler.label_parts(doc, "", PRESET, dict(ai, use_vlm=sheet is not None),
                                     image_png=sheet["png"] if sheet else None,
                                     image_ref="recognition-landmarks.png" if sheet is marked else "recognition-unmarked.png",
                                     client=client)
            assess(mode, trial, doc)


if __name__ == "__main__":
    main()
