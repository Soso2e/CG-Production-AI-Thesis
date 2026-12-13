# -*- coding: utf-8 -*-
import sys
import unittest
import ast
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from reducers.qem_core import ProgressiveQEM, simplify_progressive  # noqa: E402


def grid(size=5):
    vertices = []
    for y in range(size):
        for x in range(size):
            vertices.append((float(x), float(y), 0.0))
    faces = []
    for y in range(size - 1):
        for x in range(size - 1):
            a = y * size + x
            b = a + 1
            c = a + size
            d = c + 1
            faces.extend(((a, b, d), (a, d, c)))
    return vertices, faces


class SemanticQEMPhase2Tests(unittest.TestCase):
    def test_maya_adapter_uses_api2_uv_index_method(self):
        adapter = SCRIPTS / "reducers" / "maya_semantic_qem.py"
        source = adapter.read_text(encoding="utf-8")
        ast.parse(source)
        self.assertIn("getUVIndex(local_index, uv_set)", source)
        self.assertNotIn("getUVIndices", source)

    def test_progressive_lods_share_one_history(self):
        vertices, faces = grid(5)
        result = simplify_progressive(vertices, faces, {1: 20, 2: 12, 3: 6})
        self.assertLessEqual(result[1]["face_count"], 20)
        self.assertLessEqual(result[2]["face_count"], 12)
        self.assertLessEqual(result[3]["face_count"], 6)
        self.assertLessEqual(result[1]["collapse_count"], result[2]["collapse_count"])
        self.assertLessEqual(result[2]["collapse_count"], result[3]["collapse_count"])

    def test_collapse_history_is_deterministic(self):
        vertices, faces = grid(4)
        first = simplify_progressive(vertices, faces, {1: 8})[1]
        second = simplify_progressive(vertices, faces, {1: 8})[1]
        self.assertEqual(first["faces"], second["faces"])
        self.assertEqual(first["history"], second["history"])

    def test_semantic_importance_increases_edge_cost(self):
        vertices, faces = grid(3)
        baseline = ProgressiveQEM(vertices, faces)
        weighted = ProgressiveQEM(
            vertices,
            faces,
            vertex_channels={"semantic_importance": [1.0] * len(vertices)},
        )
        edge = next(iter(baseline.edge_faces))
        self.assertGreater(weighted._cost(*edge)[0], baseline._cost(*edge)[0])

    def test_uv_protection_adds_penalty(self):
        vertices, faces = grid(3)
        edge = (0, 1)
        baseline = ProgressiveQEM(vertices, faces)
        protected = ProgressiveQEM(vertices, faces, protected_edges={"uv": [edge]})
        self.assertGreater(protected._cost(*edge)[0], baseline._cost(*edge)[0])
        self.assertGreater(protected._cost(*edge)[1]["uv_penalty"], 0.0)

    def test_history_records_popping_displacement(self):
        vertices, faces = grid(4)
        result = simplify_progressive(vertices, faces, {1: 8})[1]
        self.assertTrue(result["history"])
        self.assertIn("displacement", result["history"][0])
        self.assertGreaterEqual(result["history"][0]["displacement"], 0.0)


if __name__ == "__main__":
    unittest.main()
