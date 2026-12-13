from __future__ import annotations

import tempfile
import sys
import unittest
from pathlib import Path

SCRIPTS_ROOT = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_ROOT))

from custom_validation.definition import DefinitionError, validate_definition
from custom_validation.scene_query import SceneQuery
from custom_validation.schema_validator import SchemaValidator
from custom_validation.store import CustomValidatorStore
from framework.contracts import ValidationState


def valid_definition():
    return {
        "schema_version": 1,
        "id": "triangle_limit_100k",
        "name": "三角形数上限",
        "tooltip": "三角形数を確認します。",
        "order": 100,
        "tags": ["geometry", "custom"],
        "severity": "fail",
        "scope": "scene",
        "target": {"kind": "mesh_transform"},
        "condition": {"type": "metric_compare", "metric": "triangle_count", "operator": ">", "value": 100000},
        "issue_template": "{asset} actual={actual} expected={expected}",
        "hint": "LODを検討してください。",
        "source": {
            "created_by": "agent", "provider": "local", "model": "test-model",
            "created_at": "2026-08-03T00:00:00+00:00", "prompt": "test",
        },
    }


class FakeSceneQuery(SceneQuery):
    def __init__(self, targets=None, metrics=None, attributes=None):
        self.targets = targets or []
        self.metrics = metrics or {}
        self.attributes = attributes or {}
    def list_targets(self, scope, kind): return list(self.targets)
    def get_metric(self, target, metric):
        if metric == "node_name": return target
        return self.metrics[(target, metric)]
    def get_attribute(self, target, attribute): return self.attributes[(target, attribute)]
    def attribute_exists(self, target, attribute): return (target, attribute) in self.attributes
    def list_connections(self, target, node_type=""): return self.attributes.get((target, "connections"), [])
    def child_type_exists(self, target, child_type): return bool(self.attributes.get((target, "child", child_type), False))
    def path_exists(self, path): return path == "/exists"


class ValidatorDefinitionTests(unittest.TestCase):
    def test_valid_definition(self):
        self.assertEqual(validate_definition(valid_definition())["id"], "triangle_limit_100k")

    def assert_invalid(self, mutate):
        payload = valid_definition()
        mutate(payload)
        with self.assertRaises(DefinitionError):
            validate_definition(payload)

    def test_rejects_unsafe_or_unknown_schema(self):
        mutations = [
            lambda value: value.pop("name"),
            lambda value: value.__setitem__("python", "exec()"),
            lambda value: value.__setitem__("severity", "error"),
            lambda value: value["condition"].__setitem__("operator", "exec"),
            lambda value: value["condition"].__setitem__("metric", "delete_scene"),
            lambda value: value.__setitem__("issue_template", "{api_key}"),
            lambda value: value.__setitem__("id", "../evil"),
            lambda value: value.__setitem__("schema_version", 2),
        ]
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                self.assert_invalid(mutate)

    def test_rejects_invalid_regex(self):
        def mutate(value):
            value["condition"] = {"type": "name_matches", "pattern": "[", "expected": True}
        self.assert_invalid(mutate)


class SchemaValidatorTests(unittest.TestCase):
    def test_numeric_fail_and_detail(self):
        query = FakeSceneQuery(
            ["meshA", "meshB"],
            {("meshA", "triangle_count"): 120000, ("meshB", "triangle_count"): 50000},
        )
        result = SchemaValidator(valid_definition(), query).execute()
        self.assertEqual(result.state, ValidationState.FAIL)
        self.assertEqual([detail.asset for detail in result.details], ["meshA"])

    def test_warning_success_and_no_target(self):
        definition = valid_definition()
        definition["severity"] = "warning"
        warning = SchemaValidator(
            definition, FakeSceneQuery(["meshA"], {("meshA", "triangle_count"): 120000})
        ).execute()
        success = SchemaValidator(
            valid_definition(), FakeSceneQuery(["meshA"], {("meshA", "triangle_count"): 1})
        ).execute()
        empty = SchemaValidator(valid_definition(), FakeSceneQuery()).execute()
        self.assertEqual(warning.state, ValidationState.WARNING)
        self.assertEqual(success.state, ValidationState.SUCCESS)
        self.assertEqual(empty.state, ValidationState.SUCCESS)
        self.assertIn("対象", empty.message)

    def test_regex_and_missing_file(self):
        regex_definition = valid_definition()
        regex_definition["condition"] = {"type": "name_matches", "pattern": "^bad_", "expected": True}
        regex_result = SchemaValidator(regex_definition, FakeSceneQuery(["bad_mesh", "good_mesh"])).execute()
        file_definition = valid_definition()
        file_definition["condition"] = {"type": "file_exists", "attribute": "fileTextureName", "expected": False}
        file_result = SchemaValidator(
            file_definition,
            FakeSceneQuery(["file1"], attributes={("file1", "fileTextureName"): "/missing"}),
        ).execute()
        self.assertEqual(len(regex_result.details), 1)
        self.assertEqual(file_result.state, ValidationState.FAIL)


class CustomStoreTests(unittest.TestCase):
    def test_save_load_enable_duplicate_delete(self):
        with tempfile.TemporaryDirectory() as temp:
            store = CustomValidatorStore(temp)
            definition = valid_definition()
            store.save(definition)
            self.assertEqual(store.get(definition["id"])["name"], definition["name"])
            self.assertFalse(store.set_enabled(definition["id"], False)["enabled"])
            duplicate = store.duplicate(definition["id"])
            self.assertNotEqual(duplicate["id"], definition["id"])
            store.delete(duplicate["id"])
            self.assertFalse((Path(temp) / f"{duplicate['id']}.validator.json").exists())

    def test_broken_json_is_reported_and_id_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temp:
            logs = []
            store = CustomValidatorStore(temp, log_callback=logs.append)
            store.save(valid_definition())
            with self.assertRaises(FileExistsError):
                store.save(valid_definition())
            (Path(temp) / "broken.validator.json").write_text("{", encoding="utf-8")
            self.assertTrue(any(record.error is not None for record in store.scan()))
            self.assertTrue(any("[VALIDATOR SAVE] target_path=" in line for line in logs))
            self.assertTrue(any("[VALIDATOR SAVE] success path=" in line for line in logs))
            self.assertTrue(any("[VALIDATOR SAVE] failed error=" in line for line in logs))

    def test_save_creates_missing_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "missing" / "custom_validators"
            store = CustomValidatorStore(root)
            path = store.save(valid_definition())
            self.assertTrue(path.is_file())
            self.assertEqual(path.parent, root.resolve())


if __name__ == "__main__":
    unittest.main()
