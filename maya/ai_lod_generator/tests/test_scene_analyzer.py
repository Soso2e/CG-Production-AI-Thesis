# -*- coding: utf-8 -*-
from __future__ import annotations

import math
import unittest
from unittest.mock import patch

from scripts import scene_analyzer


class FakeCmds:
    def __init__(self, selected=True):
        self.selected = selected

    def ls(self, *args, **kwargs):
        if kwargs.get("selection"):
            return ["|asset"] if self.selected else []
        if args and args[0] == "|asset" and kwargs.get("long"):
            return ["|asset"]
        return []

    def objExists(self, node):
        return True

    def nodeType(self, node):
        node_types = {
            "|asset": "transform",
            "|asset|assetShape": "mesh",
            "skinCluster1": "skinCluster",
            "blendShape1": "blendShape",
        }
        return node_types.get(node, "transform")

    def listRelatives(self, node, **kwargs):
        if kwargs.get("parent") and node == "|asset|assetShape":
            return ["|asset"]
        if kwargs.get("shapes") and node == "|asset":
            return ["|asset|assetShape"]
        return []

    def polyEvaluate(self, mesh, **kwargs):
        values = {
            "vertex": 100,
            "edge": 240,
            "face": 150,
            "triangle": 300,
            "uvcoord": 120,
            "worldArea": 48.5,
        }
        for key, enabled in kwargs.items():
            if enabled:
                return values[key]
        return 0

    def polyInfo(self, mesh, **kwargs):
        if kwargs.get("nonManifoldVertices"):
            return ["Non-manifold vertex: 2"]
        if kwargs.get("nonManifoldEdges"):
            return ["Non-manifold edge: 4"]
        if kwargs.get("laminaFaces"):
            return ["Lamina face: 8"]
        return []

    def exactWorldBoundingBox(self, transform):
        return [-1, -2, -3, 1, 2, 3]

    def polyUVSet(self, shape, **kwargs):
        if kwargs.get("allUVSets"):
            return ["map1"]
        return []

    def listHistory(self, shape, **kwargs):
        return ["skinCluster1", "blendShape1"]

    def listConnections(self, shapes, **kwargs):
        return ["initialShadingGroup", "materialSG"]


class SceneAnalyzerTests(unittest.TestCase):
    def test_analyze_selection_returns_lod_metrics(self):
        fake_cmds = FakeCmds()
        with patch.object(scene_analyzer, "_cmds", return_value=fake_cmds):
            analyses = scene_analyzer.analyze_selection()

        self.assertEqual(len(analyses), 1)
        data = analyses[0]
        self.assertEqual(data["triangles"], 300)
        self.assertEqual(data["non_manifold_vertices"], 1)
        self.assertEqual(data["non_manifold_edges"], 1)
        self.assertEqual(data["lamina_faces"], 1)
        self.assertTrue(data["has_skin_cluster"])
        self.assertTrue(data["has_blend_shape"])
        self.assertEqual(data["material_count"], 2)
        self.assertAlmostEqual(data["bounding_box_diagonal"], math.sqrt(56.0))

    def test_empty_selection_raises_clear_error(self):
        fake_cmds = FakeCmds(selected=False)
        with patch.object(scene_analyzer, "_cmds", return_value=fake_cmds):
            with self.assertRaisesRegex(ValueError, "ポリゴンメッシュ"):
                scene_analyzer.analyze_selection()


if __name__ == "__main__":
    unittest.main()
