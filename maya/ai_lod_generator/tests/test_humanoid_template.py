# -*- coding: utf-8 -*-
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import mesh_fixtures  # noqa: E402
from semantic import humanoid_template as ht  # noqa: E402
from semantic.contract import CATEGORIES  # noqa: E402


def _std(values):
    mean = sum(values) / len(values)
    return math.sqrt(sum((v - mean) ** 2 for v in values) / len(values))


def _centroid(vertices, face):
    return tuple(sum(vertices[i][c] for i in face) / len(face) for c in range(3))


class HumanoidTemplateBase(unittest.TestCase):
    pose = "T"

    @classmethod
    def setUpClass(cls):
        cls.vertices, cls.polygons, cls.truth = mesh_fixtures.humanoid_tpose(cls.pose)
        cls.est = ht.estimate_joints(cls.vertices, cls.polygons)
        cls.joints = cls.est["joints"]
        cls.bone_list = ht.bones(cls.joints)
        cls.binding = ht.bind_faces(cls.vertices, cls.polygons, cls.joints)
        cls.centroids = [_centroid(cls.vertices, f) for f in cls.polygons]

    def test_fixture_size(self):
        self.assertTrue(1500 <= len(self.polygons) <= 6000, len(self.polygons))

    def test_is_humanoid_and_all_joints(self):
        self.assertTrue(self.est["is_humanoid"])
        self.assertGreater(self.est["confidence"], 0.6)
        self.assertEqual(set(self.joints), set(ht.JOINT_NAMES))
        self.assertTrue(all(src == "auto" for src in self.est["source"].values()))

    def test_joints_plausible(self):
        j = self.joints
        xs = [p[0] for p in j.values()]
        self.assertEqual(j["l_hand_tip"][0], max(xs))  # left = +lateral(+X)
        self.assertEqual(j["r_hand_tip"][0], min(xs))
        self.assertGreater(j["l_hand_tip"][0], 0.7)
        self.assertEqual(j["head_top"][1], max(p[1] for p in j.values()))
        for s in ("l", "r"):
            self.assertGreater(j[s + "_hip"][1], j[s + "_knee"][1])
            self.assertGreater(j[s + "_knee"][1], j[s + "_ankle"][1])
            self.assertGreater(j[s + "_toe"][2], j[s + "_ankle"][2] + 0.1)  # toes toward +Z
            # elbow lies between shoulder and wrist laterally
            a, b, c = abs(j[s + "_shoulder"][0]), abs(j[s + "_elbow"][0]), abs(j[s + "_wrist"][0])
            self.assertTrue(a < b < c < abs(j[s + "_hand_tip"][0]))
        knee_h = j["l_knee"][1]
        self.assertTrue(0.35 < knee_h < 0.65, knee_h)
        self.assertTrue(j["pelvis"][1] < j["chest"][1] < j["neck"][1] < j["head_top"][1])

    def test_bones_use_contract_categories(self):
        self.assertGreaterEqual(len(self.bone_list), 18)
        for bone in self.bone_list:
            self.assertIn(bone["category"], CATEGORIES)
            self.assertIn(bone["side"], ("left", "right", "center"))
        self.assertEqual(ht.bones({}), [])

    def test_side_gating(self):
        b = self.binding
        n = len(self.polygons)
        for key in ("bone", "t", "dist", "labels", "categories", "sides"):
            self.assertEqual(len(b[key]), n)
        for c, side in zip(self.centroids, b["sides"]):
            if side == "left":
                self.assertGreaterEqual(c[0], -0.02)
            elif side == "right":
                self.assertLessEqual(c[0], 0.02)
        for c, label in zip(self.centroids, b["labels"]):
            if abs(c[0]) > 0.3:  # arms only
                self.assertTrue(label.startswith("l_" if c[0] > 0 else "r_"), (c, label))

    def test_binding_matches_ground_truth_limbs(self):
        for part, prefix in (("l_upper_arm", "l_"), ("l_forearm", "l_"), ("l_hand", "l_"),
                             ("r_upper_arm", "r_"), ("r_forearm", "r_"), ("r_hand", "r_"),
                             ("l_shin", "l_"), ("r_shin", "r_"), ("l_foot", "l_"), ("r_foot", "r_")):
            idx = [i for i, t in enumerate(self.truth) if t == part]
            ok = sum(1 for i in idx if self.binding["labels"][i].startswith(prefix))
            # the root of the upper arm is buried inside the torso shell, so allow some torso binding
            self.assertGreaterEqual(ok / float(len(idx)), 0.7 if "upper_arm" in part else 0.9, part)
        wrong = [i for i, t in enumerate(self.truth) if t.startswith("l_")
                 and self.binding["labels"][i].startswith("r_")]
        wrong += [i for i, t in enumerate(self.truth) if t.startswith("r_")
                  and self.binding["labels"][i].startswith("l_")]
        self.assertEqual(wrong, [])

    def test_channels_variance_and_shape(self):
        ch = ht.template_channels(self.binding, self.bone_list)
        self.assertNotIn("silhouette_importance", ch)
        self.assertEqual(set(ch), {"semantic_importance", "deformation_importance", "texture_importance",
                                   "gameplay_importance"})
        for name, values in ch.items():
            self.assertEqual(len(values), len(self.polygons))
            self.assertTrue(all(0.0 <= v <= 1.0 for v in values), name)
            self.assertGreater(_std(values), 0.1, name)

    def test_deformation_peaks_at_elbow_and_knee(self):
        ch = ht.template_channels(self.binding, self.bone_list)
        deform = ch["deformation_importance"]
        j = self.joints
        elbow_x, wrist_x = j["l_elbow"][0], j["l_wrist"][0]
        mid_x = 0.5 * (elbow_x + wrist_x)
        arm = [i for i, t in enumerate(self.truth) if t in ("l_upper_arm", "l_forearm")]
        near = [deform[i] for i in arm if abs(self.centroids[i][0] - elbow_x) < 0.04]
        mid = [deform[i] for i in arm if abs(self.centroids[i][0] - mid_x) < 0.04]
        self.assertTrue(near and mid)
        self.assertGreater(sum(near) / len(near), sum(mid) / len(mid) + 0.2)
        leg = [i for i, t in enumerate(self.truth) if t in ("l_thigh", "l_shin")]
        knee_y = j["l_knee"][1]
        mid_y = 0.5 * (knee_y + j["l_ankle"][1])
        near = [deform[i] for i in leg if abs(self.centroids[i][1] - knee_y) < 0.04]
        mid = [deform[i] for i in leg if abs(self.centroids[i][1] - mid_y) < 0.04]
        self.assertTrue(near and mid)
        self.assertGreater(sum(near) / len(near), sum(mid) / len(mid) + 0.2)

    def test_head_semantic_above_torso(self):
        ch = ht.template_channels(self.binding, self.bone_list)
        sem = ch["semantic_importance"]
        head = [sem[i] for i, c in enumerate(self.binding["categories"]) if c == "head"]
        torso = [sem[i] for i, c in enumerate(self.binding["categories"]) if c == "torso"]
        self.assertTrue(head and torso)
        self.assertGreater(min(head), 0.8)
        self.assertGreater(sum(head) / len(head), sum(torso) / len(torso) + 0.3)

    def test_profile_scales_values(self):
        base = ht.template_channels(self.binding, self.bone_list)
        scaled = ht.template_channels(self.binding, self.bone_list,
                                      {"channel_scale": {"texture_importance": 0.5}})
        self.assertAlmostEqual(scaled["texture_importance"][0], base["texture_importance"][0] * 0.5)
        self.assertEqual(scaled["semantic_importance"], base["semantic_importance"])


class HumanoidTemplateAPoseTests(HumanoidTemplateBase):
    pose = "A"

    def test_arms_hang_below_shoulder(self):
        j = self.joints
        self.assertLess(j["l_hand_tip"][1], j["l_shoulder"][1] - 0.2)


class HumanoidTemplateMiscTests(unittest.TestCase):
    def test_pins_override_joints(self):
        vertices, polygons, truth = mesh_fixtures.humanoid_tpose("T")
        auto = ht.estimate_joints(vertices, polygons)
        face = next(i for i, t in enumerate(truth) if t == "l_forearm")
        pin_pos = _centroid(vertices, polygons[face])
        est = ht.estimate_joints(vertices, polygons, pins=[
            {"key": "left_elbow", "face_id": face}, {"key": "left_hand", "face_id": 0, "label": "x"}])
        self.assertEqual(est["source"]["l_elbow"], "pin")
        self.assertEqual(est["source"]["l_hand_tip"], "pin")
        self.assertEqual(est["source"]["r_elbow"], "auto")
        for a, b in zip(est["joints"]["l_elbow"], pin_pos):
            self.assertAlmostEqual(a, b)
        self.assertNotEqual(est["joints"]["l_elbow"], auto["joints"]["l_elbow"])

    def test_z_up_matches_y_up(self):
        vertices, polygons, _ = mesh_fixtures.humanoid_tpose("T")
        # Y-up (facing +Z) -> Z-up (facing -Y, lateral +X): (x, y, z) -> (x, -z, y)
        zup = [(x, -z, y) for x, y, z in vertices]
        a = ht.estimate_joints(vertices, polygons)["joints"]
        b = ht.estimate_joints(zup, polygons, up_axis=(0, 0, 1))
        self.assertTrue(b["is_humanoid"])
        for name in ("l_hand_tip", "l_knee", "head_top", "l_toe"):
            x, y, z = a[name]
            for got, want in zip(b["joints"][name], (x, -z, y)):
                self.assertAlmostEqual(got, want, places=4)

    def test_non_humanoids_rejected(self):
        cube = mesh_fixtures.voxel_mesh([("c", (0, 0, 0), (6, 6, 6))], resolution=2)
        sphere = mesh_fixtures.sphere_mesh()
        for verts, polys in ((cube[0], cube[1]), sphere):
            est = ht.estimate_joints(verts, polys)
            self.assertFalse(est["is_humanoid"])
            self.assertEqual(est["joints"], {})
            self.assertEqual(ht.bones(est["joints"]), [])
            binding = ht.bind_faces(verts, polys, est["joints"])
            self.assertEqual(set(binding["bone"]), {-1})
        for name in ("quadruped", "hard_surface"):
            v, p, _ = mesh_fixtures.FIXTURES[name](rotation=(0.0, 0.0, 0.0))
            self.assertFalse(ht.estimate_joints(v, p)["is_humanoid"], name)


if __name__ == "__main__":
    unittest.main()
