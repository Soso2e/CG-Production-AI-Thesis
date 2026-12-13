"""Discovery can be tested outside Maya, without the Core dependency."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

MODULE = Path(__file__).resolve().parents[1] / "scripts" / "discovery_index.py"
spec = importlib.util.spec_from_file_location("discovery_index", MODULE)
module = importlib.util.module_from_spec(spec)
import sys
sys.modules[spec.name] = module
spec.loader.exec_module(module)
DiscoveryRecord = module.DiscoveryRecord
LocalDiscoveryIndex = module.LocalDiscoveryIndex


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.index = LocalDiscoveryIndex()
        module.seed_maya_2026(self.index)

    def tearDown(self):
        self.index.close()

    def test_japanese_polygon_query_discovers_maya_docs_not_executor(self):
        hits = self.index.search("ポリゴン数が多いオブジェクト教えて")
        self.assertIn("maya.cmds.polyEvaluate", {h.stable_id for h in hits})
        self.assertTrue(all(not h.executable for h in hits))

    def test_read_tool_requires_live_host_snapshot(self):
        self.index.upsert(DiscoveryRecord("runtime_capability", "scene.mesh_stats", "scene.mesh_stats", "Mesh polygon face count and triangle count", aliases="polyEvaluate polygon mesh count"))
        result = self.index.search("polygon count")
        self.assertFalse(next(h for h in result if h.stable_id == "scene.mesh_stats").executable)
        result = self.index.search("polygon count", runtime_snapshot={"scene.mesh_stats": "read_only"})
        self.assertTrue(next(h for h in result if h.stable_id == "scene.mesh_stats").executable)

    def test_write_risk_never_executable_in_research(self):
        self.index.upsert(DiscoveryRecord("runtime_capability", "mesh.delete", "mesh.delete", "delete mesh geometry", aliases="mesh polygon count"))
        result = self.index.search("mesh", runtime_snapshot={"mesh.delete": "safe_write"})
        self.assertFalse(next(h for h in result if h.stable_id == "mesh.delete").executable)

    def test_stale_runtime_record_not_trusted_after_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "index.db")
            index = LocalDiscoveryIndex(path)
            index.upsert(DiscoveryRecord("runtime_capability", "asset.validate", "asset.validate", "validate polygon mesh", aliases="mesh count"))
            index.close()
            second = LocalDiscoveryIndex(path)
            hits = second.search("mesh")
            self.assertFalse(next(h for h in hits if h.stable_id == "asset.validate").executable)
            second.close()

    def test_upsert_is_idempotent(self):
        record = DiscoveryRecord("product_doc", "test", "test", "mesh polygon sample")
        self.index.upsert(record)
        self.index.upsert(record)
        self.assertEqual(1, len([h for h in self.index.search("sample") if h.stable_id == "test"]))

    def test_maya_version_filter(self):
        self.assertFalse(any(h.kind == "maya_command_doc" for h in self.index.search("polyEvaluate", maya_version="2025")))

    def test_ftsmatch_syntax_is_inert(self):
        self.assertIsInstance(self.index.search('" OR polyEvaluate: *'), list)
        self.assertEqual([], self.index.search(""))

    def test_snapshot_fails_closed(self):
        definitions = [
            {"name": "a", "risks": ["read_only"]},
            {"name": "b", "risks": ["safe_write"]},
            {"name": "c", "risks": ["read_only", "safe_write"]},
            {"name": "a", "risks": ["read_only"]},
            {"name": "d"},
        ]
        self.assertEqual({"a": "blocked", "b": "blocked", "c": "blocked"}, module.snapshot_read_risks(definitions))

    def test_index_runtime_definitions(self):
        definitions = [{"name": "asset.validate", "risks": ["read_only"], "description": "Asset mesh polygon validation", "version": "1.0"}]
        snapshot = module.index_runtime_definitions(self.index, definitions)
        self.assertEqual("read_only", snapshot["asset.validate"])
        self.assertTrue(any(h.executable for h in self.index.search("Asset mesh", runtime_snapshot=snapshot)))

    def test_bad_identity_rejected(self):
        with self.assertRaises(ValueError):
            self.index.upsert(DiscoveryRecord("arbitrary_python", "evil", "run", "x"))


if __name__ == "__main__":
    unittest.main()
