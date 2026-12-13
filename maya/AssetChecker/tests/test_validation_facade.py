from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from framework.facade import validate_scene, execute_validator
from framework.contracts import ValidationResult, ValidationState
from framework.validators import Detail
from custom_validation.schema_validator import SchemaValidator
from test_custom_validator_engine import FakeSceneQuery, valid_definition

class FacadeTests(unittest.TestCase):
    def test_exception_is_error_not_fail(self):
        v = SimpleNamespace(name='bad', execute=lambda: 1/0)
        self.assertEqual(execute_validator(v).state, ValidationState.ERROR)
    def test_invalid_result_is_error(self):
        self.assertEqual(execute_validator(SimpleNamespace(name='bad', execute=lambda: None)).state, ValidationState.ERROR)
    def test_no_target_is_not_pass(self):
        data = validate_scene([], scope='selection', scene_query=FakeSceneQuery())
        self.assertEqual(data['findings'], [])
        self.assertIn('empty_selection', data['unchecked'])
    def test_scene_validator_not_executed_for_selection(self):
        v = SimpleNamespace(name='scene', execute=lambda: self.fail('scene-wide executed'))
        data = validate_scene([v], scope='selection', targets=['a'], scene_query=FakeSceneQuery())
        self.assertEqual(data['results'][0]['status'], 'unsupported')
    def test_custom_targets_and_values(self):
        q = FakeSceneQuery(['a', 'b'], {('a','triangle_count'):120001, ('b','triangle_count'):1})
        v = SchemaValidator(valid_definition(), q)
        data = validate_scene([v], scope='selection', targets=['a'], scene_query=q)
        self.assertEqual([f['target'] for f in data['findings']], ['a'])
        self.assertEqual(data['findings'][0]['value'], 120001)
        self.assertEqual(data['findings'][0]['status'], 'fail')
        self.assertIs(v.scene_query, q)
    def test_empty_custom_is_skipped(self):
        q = FakeSceneQuery()
        data = validate_scene([SchemaValidator(valid_definition(),q)], scene_query=q)
        self.assertEqual(data['results'][0]['status'], 'skipped')
    def test_unknown_id_error(self):
        data = validate_scene([], validator_ids=['unknown'], scene_query=FakeSceneQuery())
        self.assertEqual(data['results'][0]['status'], 'ERROR')
    def test_callable_fixer_not_serialized(self):
        import json
        v = SimpleNamespace(name='scene', execute=lambda: ValidationResult.fail(details=[Detail(asset='a',fixer=lambda:None)]))
        data = validate_scene([v], scene_query=FakeSceneQuery())
        json.dumps(data, allow_nan=False)
        self.assertEqual(data['results'][0]['status'], 'FAIL')
    def test_state_distinctions(self):
        for state in ValidationState:
            with self.subTest(state=state):
                v=SimpleNamespace(name='v', execute=lambda:ValidationResult(state))
                data=validate_scene([v],scene_query=FakeSceneQuery())
                expected='unchecked' if state in (ValidationState.PENDING,ValidationState.RUNNING) else state.name
                self.assertEqual(data['results'][0]['status'],expected)
    def test_ui_calls_common_runner(self):
        source=(Path(__file__).resolve().parents[1]/'scripts/ui/asset_validation_tab.py').read_text(encoding='utf-8')
        self.assertIn('execute_validator(validator)',source)
        self.assertNotIn('validator.execute()',source)

class ProviderContractTests(unittest.TestCase):
    def test_core_definition_and_schema(self):
        import importlib.util
        spec=importlib.util.spec_from_file_location('asset_provider',Path(__file__).resolve().parents[1]/'scripts/capability_provider.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        try:
            from sona_agent_core.models import ToolDefinition
            from sona_agent_core.adapters.capability import validate_definition
            from jsonschema import Draft202012Validator
        except ImportError:
            self.skipTest('optional Core capability host dependency')
        definition=ToolDefinition.model_validate(module.definitions()[0])
        validate_definition(definition)
        Draft202012Validator(definition.output_schema).validate(validate_scene([],scene_query=FakeSceneQuery()))
        with self.assertRaises(Exception):
            Draft202012Validator(definition.input_schema).validate({'scope':'selection','targets':[]})

    def test_topology_explicit_target_reaches_existing_engine(self):
        import types
        from unittest.mock import patch
        from framework.validators import CheckFile
        calls=[]
        cmds=types.ModuleType('maya.cmds')
        cmds.ls=lambda **kw: self.fail('scene scan used')
        cmds.polyEvaluate=lambda mesh,**kw: calls.append(mesh) or 1
        cmds.polyInfo=lambda face,**kw: ['FACE 0: 0 1 2 3 4']
        cmds.listRelatives=lambda shape,**kw: ['|selected']
        maya=types.ModuleType('maya');maya.cmds=cmds
        with patch.dict(sys.modules,{'maya':maya,'maya.cmds':cmds}):
            import importlib
            for name in ('validator_library.Common','validator_library.topology._helpers','validator_library.topology.ngon'):
                if name in sys.modules:
                    importlib.reload(sys.modules[name])
            module=importlib.import_module('validator_library.topology.ngon')
            query=FakeSceneQuery();query.targets_for=lambda targets,kind:['|selected|shape']
            data=validate_scene([CheckFile(module)],scope='selection',targets=['|selected'],scene_query=query)
        self.assertEqual(calls,['|selected|shape'])
        self.assertEqual(data['results'][0]['status'],'FAIL')

class IntegrationFailureRegressionTests(unittest.TestCase):
    def test_broken_custom_definition_remains_error_in_selection(self):
        from framework.validators import ValidatorLoadError
        data=validate_scene([ValidatorLoadError('custom:broken',ValueError('bad definition'))],
            scope='selection',targets=['a'],scene_query=FakeSceneQuery())
        self.assertEqual(data['results'][0]['status'],'ERROR')
        self.assertEqual(data['findings'][0]['status'],'error')
    def test_strict_query_none_is_unmeasured_not_zero(self):
        from custom_validation.scene_query import MayaSceneQuery
        cmds=SimpleNamespace(nodeType=lambda t:'mesh',polyEvaluate=lambda *a,**kw:None)
        with self.assertRaises(ValueError):MayaSceneQuery(cmds,strict=True).get_metric('a','triangle_count')
        self.assertEqual(MayaSceneQuery(cmds).get_metric('a','triangle_count'),0)
