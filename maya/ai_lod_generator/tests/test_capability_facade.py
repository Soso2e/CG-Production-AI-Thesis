import unittest
from unittest.mock import patch
from scripts import facade, scene_analyzer
from test_scene_analyzer import FakeCmds

class LodFacadeTests(unittest.TestCase):
    def fake(self):
        fake=FakeCmds(); original=fake.ls
        fake.ls=lambda *a,**kw:['uuid'] if kw.get('uuid') else original(*a,**kw)
        fake.file=lambda **kw:'scene.ma'
        return fake
    def test_analyze_existing_engine(self):
        with patch.object(scene_analyzer,'_cmds',return_value=self.fake()):result=facade.analyze(['|asset'],'r')
        self.assertEqual(result['meshes'][0]['triangles'],300)
        self.assertTrue(any(f['metric']=='lod_readiness' and f['status']=='skipped' for f in result['findings']))
    def test_local_plan_stamp(self):
        with patch.object(scene_analyzer,'_cmds',return_value=self.fake()):result=facade.create_plan(['|asset'])
        self.assertEqual(result['plans'][0]['source'],'|asset')
        self.assertNotIn('api_token',result['plans'][0]['settings']['ai'])
    def test_no_host_denied(self):
        with self.assertRaises(PermissionError):facade.generate({})
    def test_mismatch_denied(self):
        with patch.object(scene_analyzer,'_cmds',return_value=self.fake()):
            plan=facade.create_plan(['|asset'])['plans'][0];plan['source_stamp']='wrong'
            with self.assertRaises(ValueError):facade.generate(plan,authorize=lambda p:True)
    def test_deformation_unsupported(self):
        with patch.object(scene_analyzer,'_cmds',return_value=self.fake()):
            plan=facade.create_plan(['|asset'])['plans'][0]
            with patch.object(facade,'generate_lods',side_effect=AssertionError('write')):result=facade.generate(plan,authorize=lambda p:True)
        self.assertIsNone(result['report'])
        self.assertIn('unsupported',result['unchecked'][0])
    def test_topology_error_not_zero(self):
        fake=self.fake();fake.polyInfo=lambda *a,**kw:(_ for _ in ()).throw(RuntimeError('unavailable'))
        with patch.object(scene_analyzer,'_cmds',return_value=fake):
            with self.assertRaises(RuntimeError):facade.analyze(['|asset'])
    def test_none_count_not_zero(self):
        fake=self.fake();fake.polyEvaluate=lambda *a,**kw:None
        with patch.object(scene_analyzer,'_cmds',return_value=fake):
            with self.assertRaises(ValueError):facade.analyze(['|asset'])
    def test_empty_targets(self):
        with patch.object(scene_analyzer,'_cmds',return_value=self.fake()):result=facade.analyze([])
        self.assertEqual(result['unchecked'],['no_mesh'])
    def test_ui_shared_generation(self):
        from pathlib import Path
        source=(Path(__file__).resolve().parents[1]/'scripts/phase2_patch.py').read_text()
        self.assertIn('from .facade import generate_lods',source)
    def test_poly_dispatch(self):
        with patch.object(facade,'_POLY_GENERATE',return_value={'old':True}) as p:self.assertEqual(facade.generate_lods({},['|asset']),{'old':True})
        p.assert_called_once()
    def test_semantic_dispatch(self):
        with patch.object(facade.phase2_generator,'generate_lods',return_value={'qem':True}) as p:self.assertEqual(facade.generate_lods({'reducer_mode':'semantic_qem'},['|asset']),{'qem':True})
        p.assert_called_once()
    def test_evaluate_skipped_no_capture(self):
        with patch.object(facade.phase3_maya_metrics,'evaluate_pair',return_value={'metrics':{'skin_error':None}}) as p:result=facade.evaluate('s','c')
        self.assertFalse(p.call_args.kwargs['capture_multiview'])
        self.assertEqual(result['findings'][0]['status'],'skipped')
    def test_contract(self):
        import importlib.util
        from pathlib import Path
        spec=importlib.util.spec_from_file_location('lod_provider',Path(__file__).resolve().parents[1]/'scripts/capability_provider.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        try:
            from sona_agent_core.models import ToolDefinition
            from sona_agent_core.adapters.capability import validate_definition
        except ImportError:self.skipTest('optional Core host')
        definitions=module.definitions()
        for raw in definitions:validate_definition(ToolDefinition.model_validate(raw))
        self.assertEqual({d['name']:d['risks'] for d in definitions}['lod.evaluate'],['safe_write'])
