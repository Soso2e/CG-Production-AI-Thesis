from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

SCRIPTS_ROOT = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_ROOT))


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


maya_module = ModuleType("maya")
maya_cmds_module = ModuleType("maya.cmds")
maya_api_module = ModuleType("maya.api")
maya_openmaya_module = ModuleType("maya.api.OpenMaya")
maya_module.cmds = maya_cmds_module
maya_module.api = maya_api_module
maya_api_module.OpenMaya = maya_openmaya_module
sys.modules.setdefault("maya", maya_module)
sys.modules.setdefault("maya.cmds", maya_cmds_module)
sys.modules.setdefault("maya.api", maya_api_module)
sys.modules.setdefault("maya.api.OpenMaya", maya_openmaya_module)

transform_helpers = _load_module(
    "assetchecker_test_transform_helpers",
    SCRIPTS_ROOT / "validator_library" / "transform" / "_helpers.py",
)
topology_helpers = _load_module(
    "assetchecker_test_topology_helpers",
    SCRIPTS_ROOT / "validator_library" / "topology" / "_helpers.py",
)
uv_helpers = _load_module(
    "assetchecker_test_uv_helpers",
    SCRIPTS_ROOT / "validator_library" / "uv" / "_helpers.py",
)
loader_module = _load_module(
    "assetchecker_test_loader",
    SCRIPTS_ROOT / "framework" / "loader.py",
)


class BuiltinValidatorRegressionTests(unittest.TestCase):
    def test_support_module_is_not_treated_as_validator(self) -> None:
        support = ModuleType("validator_library.uv.uv")
        support.filter_uv_flipped = lambda: None
        self.assertFalse(loader_module._module_declares_validator(support))

    def test_partial_validator_is_still_a_validator_candidate(self) -> None:
        broken = ModuleType("validator_library.test.broken")
        broken.name = "Broken"
        self.assertTrue(loader_module._module_declares_validator(broken))

    def test_transform_freeze_allows_float_residue(self) -> None:
        values = {
            ".translate": (1e-8, -1e-8, 0.0),
            ".rotate": (0.0, 0.0, 1e-8),
            ".scale": (1.0 + 1e-8, 1.0, 1.0 - 1e-8),
            ".shear": (0.0, 0.0, 0.0),
        }

        def get_attr(attribute: str):
            for suffix, value in values.items():
                if attribute.endswith(suffix):
                    return [value]
            raise AssertionError(attribute)

        with patch.object(transform_helpers, "cmds", SimpleNamespace(getAttr=get_attr)):
            self.assertTrue(transform_helpers.is_frozen("|asset"))

    def test_face_area_uses_poly_evaluate(self) -> None:
        calls = []

        def poly_evaluate(component: str, **kwargs):
            calls.append((component, kwargs))
            return [0.25]

        with patch.object(
            topology_helpers,
            "cmds",
            SimpleNamespace(polyEvaluate=poly_evaluate),
        ):
            self.assertEqual(topology_helpers.get_face_area("|mesh|shape", 3), 0.25)

        self.assertEqual(calls, [("|mesh|shape.f[3]", {"faceArea": True})])

    def test_poly_info_parser_collects_every_component(self) -> None:
        line = "Non-manifold edge: mesh.e[1] mesh.e[4] mesh.e[8:9]"
        self.assertEqual(
            topology_helpers.component_suffixes(line, "e"),
            [".e[1]", ".e[4]", ".e[8:9]"],
        )

    def test_find_t_vertices_fast_detects_mid_edge_and_stays_fast(self) -> None:
        import time

        # Simple mesh with one T-vertex (index 2) sitting strictly inside edge (0, 1).
        points = [
            (0.0, 0.0, 0.0),
            (2.0, 0.0, 0.0),
            (1.0, 0.0, 0.0),  # T-vertex on (0, 1)
            (0.0, 2.0, 0.0),
        ]
        edges = [(0, 1), (0, 3), (1, 3)]
        self.assertEqual(topology_helpers.find_t_vertices_fast(points, edges), {2})

        # Grid benchmark: 5,041 vertices and ~10,000 edges should finish well under 1s.
        n = 71
        grid_points = [(float(x), float(y), 0.0) for y in range(n) for x in range(n)]
        grid_edges = []
        for y in range(n):
            for x in range(n):
                idx = y * n + x
                if x + 1 < n:
                    grid_edges.append((idx, idx + 1))
                if y + 1 < n:
                    grid_edges.append((idx, idx + n))
        # Add one synthetic T-vertex on edge (0, 1).
        t_idx = len(grid_points)
        grid_points.append((0.5, 0.0, 0.0))

        started = time.monotonic()
        found = topology_helpers.find_t_vertices_fast(grid_points, grid_edges)
        elapsed = time.monotonic() - started
        self.assertEqual(found, {t_idx})
        self.assertLess(elapsed, 1.0)

    def test_has_overlapping_uv_aabbs_sweep_and_prune(self) -> None:
        non_overlapping = [
            (0.0, 0.2, 0.0, 0.2),
            (0.3, 0.5, 0.0, 0.2),
            (0.6, 0.8, 0.5, 0.9),
        ]
        self.assertFalse(uv_helpers.has_overlapping_uv_aabbs(non_overlapping))

        overlapping = [
            (0.6, 0.9, 0.0, 0.3),
            (0.0, 0.4, 0.0, 0.4),
            (0.2, 0.5, 0.2, 0.5),
        ]
        self.assertTrue(uv_helpers.has_overlapping_uv_aabbs(overlapping))


if __name__ == "__main__":
    unittest.main()
