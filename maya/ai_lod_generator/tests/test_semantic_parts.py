# -*- coding: utf-8 -*-
"""Geometry segmentation, region contract, AI labelling, region scoring, run log."""
import json
import os
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))  # maya/ for _installer_core

import mesh_fixtures  # noqa: E402
from semantic import contract, part_labeler, part_render, segmentation  # noqa: E402
import region_quality  # noqa: E402
import run_log  # noqa: E402
from ai.lm_studio_client import LMStudioError  # noqa: E402


def segment(name, resolution=2, rotation=None):
    builder = mesh_fixtures.FIXTURES[name]
    kwargs = {"resolution": resolution}
    if rotation is not None:
        kwargs["rotation"] = rotation
    vertices, faces, labels = builder(**kwargs)
    return segmentation.segment(vertices, faces), vertices, faces, labels


def purity(result, labels, truth):
    """Best (purity, recall) of any part for the ground-truth label."""
    total = sum(1 for label in labels if label == truth)
    best = (0.0, 0.0)
    for region in result["regions"]:
        hits = sum(1 for f in region["face_indices"] if labels[f] == truth)
        if hits:
            candidate = (hits / float(region["face_count"]), hits / float(total))
            if candidate[0] * candidate[1] > best[0] * best[1]:
                best = candidate
    return best


def document_from(result, vertices=None):
    document = contract.new_document({"node": "test", "face_count": result["face_count"],
                                      "triangle_count": result["triangle_count"], "component_count":
                                      result["component_count"]})
    document["regions"] = result["regions"]
    document["face_region"] = result["face_region"]
    document["segmentation"] = {"pca_frame": result["pca_frame"]}
    return document


class SegmentationTests(unittest.TestCase):
    def test_partition_is_complete_and_valid_for_every_fixture(self):
        for name in mesh_fixtures.FIXTURES:
            with self.subTest(name=name):
                result, _, faces, _ = segment(name)
                self.assertEqual(len(result["face_region"]), len(faces))
                covered = Counter(f for r in result["regions"] for f in r["face_indices"])
                self.assertEqual(len(covered), len(faces))
                self.assertTrue(all(count == 1 for count in covered.values()))
                self.assertEqual(contract.validate(document_from(result)), [])

    def test_single_object_humanoid_limbs_are_separated(self):
        # Known limitation (documented): at resolution 3 one leg keeps ~1/3 of
        # the lower torso (purity 0.68); resolution 2 is the regression gate.
        result, _, _, labels = segment("humanoid", resolution=2)
        for limb in ("arm_a", "arm_b", "leg_a", "leg_b"):
            p, r = purity(result, labels, limb)
            self.assertGreaterEqual(p, 0.9, limb)
            # junction faces (shoulder/hip) may stay in the core
            self.assertGreaterEqual(r, 0.7, limb)
        arms = [r for r in result["regions"] if purity({"regions": [r]}, labels, "arm_a")[0] > 0.9
                or purity({"regions": [r]}, labels, "arm_b")[0] > 0.9]
        self.assertTrue(all(r["symmetry_pair_id"] for r in arms))

    def test_quadruped_legs_tail_and_head(self):
        result, _, _, labels = segment("quadruped", resolution=2)
        for part in ("leg_fa", "leg_fb", "leg_ba", "leg_bb", "tail"):
            p, r = purity(result, labels, part)
            self.assertGreaterEqual(p, 0.9, part)
            self.assertGreaterEqual(r, 0.5, part)

    def test_hard_surface_antenna_and_asymmetric_thin_parts(self):
        result, _, _, labels = segment("hard_surface", resolution=2)
        self.assertGreaterEqual(purity(result, labels, "antenna")[0], 0.9)
        result, _, _, labels = segment("asymmetric", resolution=2)
        for part in ("tail", "thin_arm"):
            self.assertGreaterEqual(purity(result, labels, part)[0], 0.9, part)

    def test_world_rotation_does_not_change_what_is_found(self):
        # Voxel fixtures have exact geodesic ties, so tie-breaking (not world
        # axes) can move a few junction faces; the parts found must not change.
        counts = []
        for rotation in ((0.0, 0.0, 0.0), (1.0, -0.4, 2.2), (2.5, 1.3, -0.7)):
            result, _, _, labels = segment("quadruped", rotation=rotation)
            counts.append(len(result["regions"]))
            for part in ("leg_fa", "leg_fb", "leg_ba", "leg_bb", "tail"):
                self.assertGreaterEqual(purity(result, labels, part)[0], 0.9, (rotation, part))
        self.assertLessEqual(max(counts) - min(counts), 1)

    def test_deterministic(self):
        a, *_ = segment("asymmetric")
        b, *_ = segment("asymmetric")
        self.assertEqual(a["face_region"], b["face_region"])

    def test_thin_protrusions_get_a_minimum_cross_section_floor(self):
        result, _, _, labels = segment("humanoid", resolution=3)
        for region in result["regions"]:
            if region["role"] == "protrusion" and region["descriptors"]["elongation"] >= 1.5:
                self.assertGreaterEqual(region["constraints"]["min_cross_section_segments"], 6)
                self.assertGreater(region["constraints"]["min_triangles"], 0)

    def test_hints_are_reported_as_overlap_only(self):
        vertices, faces, labels = mesh_fixtures.humanoid(resolution=1)
        hint = {"id": "set:left_arm", "face_indices": [i for i, l in enumerate(labels) if l == "arm_a"]}
        result = segmentation.segment(vertices, faces, hints=[hint])
        overlaps = [r["metadata_overlap"].get("set:left_arm", 0) for r in result["regions"]]
        self.assertGreater(max(overlaps), 0.8)

    def test_small_separate_shells_join_nearest_part(self):
        vertices, faces, _ = mesh_fixtures.humanoid(resolution=1)
        base = len(vertices)
        extra_v, extra_f, _ = mesh_fixtures.voxel_mesh([("button", (0, 5, 3), (1, 6, 4))], (0.3, 0.7, 0.2))
        result = segmentation.segment(vertices + extra_v, faces + [[i + base for i in f] for f in extra_f])
        self.assertEqual(sum(1 for r in result["regions"] if r["role"] == "isolated_shell"), 0)
        self.assertEqual(sum(r["attached_shell_count"] for r in result["regions"]), 1)

    def test_cancel(self):
        vertices, faces, _ = mesh_fixtures.humanoid()
        with self.assertRaises(segmentation.Cancelled):
            segmentation.segment(vertices, faces, cancel=lambda: True)


class RenderTests(unittest.TestCase):
    def test_region_sheet_png(self):
        result, vertices, faces, _ = segment("humanoid", resolution=1)
        ids = [r["region_id"] for r in result["regions"]]
        sheet = part_render.region_sheet(vertices, faces, result["pca_frame"], result["face_region"], ids, size=64)
        self.assertTrue(sheet["png"].startswith(b"\x89PNG"))
        self.assertEqual(set(sheet["legend"].values()), set(ids))
        visible = set(f for b in sheet["buffers"] for f in b["face_ids"] if f >= 0)
        self.assertGreater(len(visible), 0)


class FakeClient(object):
    def __init__(self, models=("qwen3-8b", "qwen2.5-vl-7b"), answer=None, fail_modes=()):
        self.models = list(models)
        self.answer = answer
        self.fail_modes = set(fail_modes)
        self.calls = []

    def list_models(self):
        if "list" in self.fail_modes:
            raise LMStudioError("connection refused")
        return self.models

    def chat_json(self, model, messages, schema_name, schema, temperature=0.1, max_tokens=1200):
        has_image = isinstance(messages[1]["content"], list)
        self.calls.append((model, has_image))
        if ("vlm" if has_image else "llm") in self.fail_modes:
            raise LMStudioError("HTTP 500")
        return self.answer(schema) if callable(self.answer) else self.answer


def answer_all(category="arm", confidence=0.9, policy="preserve_silhouette"):
    def build(schema):
        ids = schema["properties"]["regions"]["items"]["properties"]["region_id"]["enum"]
        return {"asset_summary": "test", "uncertain_region_ids": [],
                "regions": [{"region_id": rid, "category": category, "label": category, "side": "unknown",
                             "confidence": confidence, "protection_policy": policy, "rationale": "r",
                             "importance": {c: 0.7 for c in contract.CHANNELS}} for rid in ids]}
    return build


AI_ON = {"evaluation_mode": "ai_assisted", "base_url": "http://127.0.0.1:1234/v1", "use_vlm": True}


class LabelerTests(unittest.TestCase):
    def setUp(self):
        result, *_ = segment("humanoid", resolution=1)
        self.document = document_from(result)

    def test_vlm_is_used_first_with_image(self):
        client = FakeClient(answer=answer_all())
        part_labeler.label_parts(self.document, "keep limbs", "custom", AI_ON, image_png=b"\x89PNG", client=client)
        self.assertEqual(self.document["ai"]["mode"], "vlm")
        self.assertEqual(client.calls[0], ("qwen2.5-vl-7b", True))
        self.assertTrue(all(r["semantic"]["label_source"] == "vlm" for r in contract.partition_regions(self.document)))
        request = self.document["ai"]["attempts"][0]["request"]
        self.assertNotIn("base64", json.dumps(request))

    def test_vlm_failure_falls_back_to_llm_then_geometry(self):
        client = FakeClient(answer=answer_all(), fail_modes=("vlm",))
        part_labeler.label_parts(self.document, "", "custom", AI_ON, image_png=b"x", client=client)
        self.assertEqual(self.document["ai"]["mode"], "llm")
        client = FakeClient(answer=answer_all(), fail_modes=("vlm", "llm"))
        part_labeler.label_parts(self.document, "", "custom", AI_ON, image_png=b"x", client=client)
        self.assertEqual(self.document["ai"]["mode"], "fallback")
        self.assertIn("AI/VLM未使用", self.document["ai"]["notice"])
        self.assertTrue(all(contract.effective_category(r["semantic"]) == "unknown"
                            for r in contract.partition_regions(self.document)))

    def test_server_down_and_ai_off_are_explicit(self):
        part_labeler.label_parts(self.document, "", "custom", AI_ON, client=FakeClient(fail_modes=("list",)))
        self.assertIn("接続できません", self.document["ai"]["reason"])
        part_labeler.label_parts(self.document, "", "custom", {"evaluation_mode": "rule_based"})
        self.assertEqual(self.document["ai"]["mode"], "fallback")

    def test_low_confidence_is_unknown_and_thin_parts_cannot_be_sacrificed(self):
        client = FakeClient(answer=answer_all("arm", 0.3, "reduce_aggressively"))
        part_labeler.label_parts(self.document, "", "custom", AI_ON, client=client)
        for region in contract.partition_regions(self.document):
            self.assertEqual(contract.effective_category(region["semantic"]), "unknown")
            if region["role"] == "protrusion" and region["area_ratio"] >= 0.01:
                self.assertEqual(region["semantic"]["protection_policy"], "preserve_silhouette")

    def test_missing_and_unknown_ids(self):
        def partial(schema):
            ids = schema["properties"]["regions"]["items"]["properties"]["region_id"]["enum"]
            payload = answer_all()(schema)
            payload["regions"] = payload["regions"][:1] + [dict(payload["regions"][0], region_id="part:99")]
            return payload
        part_labeler.label_parts(self.document, "", "custom", AI_ON, client=FakeClient(answer=partial))
        warnings = " ".join(self.document["ai"]["warnings"])
        self.assertIn("part:99", warnings)
        self.assertIn("幾何フォールバック", warnings)

    def test_priority_regions_adapter(self):
        part_labeler.label_parts(self.document, "", "custom", AI_ON, client=FakeClient(answer=answer_all()))
        priority = contract.to_priority_regions(self.document)
        self.assertEqual(len(priority), len(contract.partition_regions(self.document)))
        self.assertEqual(set(priority[0]["weights"]), set(contract.CHANNELS))


class ContractTests(unittest.TestCase):
    def test_budget_floor_is_enforced(self):
        result, *_ = segment("humanoid", resolution=1)
        document = document_from(result)
        region = next(r for r in document["regions"] if r["role"] == "protrusion")
        document["budget"] = {"per_lod": {"3": {"regions": {region["region_id"]: {"target_triangles": 0}}}}}
        self.assertTrue(any("below floor" in e for e in contract.validate(document)))
        document["budget"]["per_lod"]["3"]["regions"][region["region_id"]]["floor_waived_reason"] = "user"
        self.assertEqual(contract.validate(document), [])

    def test_stale_detection(self):
        document = contract.new_document({"face_count": 10, "topology_stamp": "abc"})
        self.assertIsNone(contract.stale_reason(document, 10, "abc"))
        self.assertEqual(contract.stale_reason(document, 11, "abc"), "face count changed")
        self.assertEqual(contract.stale_reason(document, 10, "zzz"), "topology changed")


class RegionScoreTests(unittest.TestCase):
    def test_lost_region_scores_zero_and_caps_overall(self):
        good = region_quality.score_region({"normalized_mean_error": 0.01, "normalized_p95_error": 0.03,
                                            "thickness_retention": 0.98, "silhouette_iou": 0.97, "coverage": 1.0,
                                            "candidate_triangles": 50})
        lost = region_quality.score_region({"normalized_mean_error": 0.5, "normalized_p95_error": 1.0,
                                            "thickness_retention": 0.1, "silhouette_iou": 0.1, "coverage": 0.2,
                                            "candidate_triangles": 0})
        self.assertGreater(good["score"], 95)
        self.assertTrue(lost["lost"])
        self.assertEqual(lost["score"], 0.0)
        regions = [{"region_id": "a", "semantic": {"importance": {c: 0.9 for c in contract.CHANNELS}}},
                   {"region_id": "b", "semantic": {"importance": {c: 0.2 for c in contract.CHANNELS}}}]
        overall = region_quality.aggregate(regions, {"a": lost, "b": good})
        self.assertLessEqual(overall["overall_score"], 40)
        self.assertEqual(overall["worst_region_id"], "a")
        self.assertEqual(overall["lost_region_ids"], ["a"])

    def test_worst_region_dominates_average(self):
        regions = [{"region_id": str(i), "semantic": {}} for i in range(10)]
        results = {str(i): {"score": 95.0} for i in range(9)}
        results["9"] = {"score": 30.0}
        overall = region_quality.aggregate(regions, results)
        self.assertLess(overall["overall_score"], 60)
        self.assertGreater(overall["mean_region_score"], 85)


class RunLogTests(unittest.TestCase):
    def test_report_is_saved_redacted_and_linked_to_feedback(self):
        result, *_ = segment("humanoid", resolution=1)
        document = document_from(result)
        part_labeler.apply_fallback(document, "test")
        output = {"meshes": [{"source": "body", "method": "semantic_qem", "lods": [
            {"level": 1, "selected_node": "body_LOD1", "selected_metrics": {"score": 90},
             "quality_warnings": ["部位消失の疑い: part:01"],
             "region_evaluation": {"worst_region_score": 12.0, "lost_region_count": 1}}]}]}
        settings = {"ai": {"api_token": "sk-secret-123456", "evaluation_mode": "ai_assisted"}}
        report = run_log.build(output, settings, {"body": {"region_contract": document}}, run_id="a" * 32,
                               run_code="AAAA-AAAA", tool_version="0.11.0", intent="keep sk-secret-123456")
        text = json.dumps(report, ensure_ascii=False)
        self.assertNotIn("sk-secret-123456", text)
        self.assertEqual(report["summary"]["lost_region_count"], 1)
        self.assertEqual(report["sources"][0]["region_contract"]["lods"][0]["evaluation"]["worst_region_score"], 12.0)
        with tempfile.TemporaryDirectory() as folder:
            path = run_log.save(report, Path(folder))
            self.assertTrue(os.path.exists(path))
            self.assertIn("AAAA-AAAA", path)
        metrics = run_log.telemetry_metrics(report)
        from _installer_core.feedback.client import safe_metrics
        self.assertEqual(safe_metrics(metrics), metrics)


if __name__ == "__main__":
    unittest.main()
