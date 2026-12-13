import importlib.util
from pathlib import Path
import sys
import time
import unittest
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from MayaAgent.scripts.agent import MayaAIAgent
from MayaAgent.scripts.capabilities import CapabilityProvider
from MayaAgent.scripts.host import attach_dcc_selection
from SonaTools.scripts.capability_discovery import discover


def definitions(product):
    spec=importlib.util.spec_from_file_location('test_product_'+product,ROOT/product/'scripts/capability_provider.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module.definitions()

def measured(name,r,value=321,status='measured'):
    finding={'target':'|mesh','source':name,'metric':'triangles','value':value,'unit':'triangles',
             'status':status,'conditions':{'scope':'selection'},'request_id':r}
    data={'findings':[finding],'unchecked':[],'request_id':r}
    if name=='asset.validate':data['results']=[]
    return data


def provider(products=('AssetChecker','ai_lod_generator'),behavior=None,grounding=None,cancelled=None,dispatcher=None):
    bindings=[]
    for product in products:
        for raw in definitions(product):
            from sona_agent_core import ToolDefinition
            name=raw['name']
            callback=lambda args,r,name=name:behavior(name,args,r) if behavior else measured(name,r)
            bindings.append({'product':product,'definition':ToolDefinition.model_validate(raw),'callback':callback})
    return CapabilityProvider({'products':[],'bindings':bindings},dispatcher or (lambda fn:fn()),
        grounding=grounding or (lambda:{'targets':['|mesh']}),
        inspector=lambda targets:{'nodes':[{'target':t,'type':'transform'} for t in targets]},cancelled=cancelled)

class IntegrationTests(unittest.TestCase):
    def run_agent(self,p=None,**kwargs):
        return MayaAIAgent(p or provider(),**kwargs).run('選択中のこのキャラクターをゲーム用にチェックして')
    def test_both(self):
        result=self.run_agent()
        self.assertEqual({e.capability for e in result.evidence},{'asset.validate','lod.analyze'})
        self.assertEqual(result.tool_calls,3)
        self.assertTrue(all(c.evidence_ids for c in result.claims))
        self.assertTrue(all(e.data['execution_id'] and e.data['tool_call_id'] for e in result.evidence))
    def test_asset_only(self):
        result=self.run_agent(provider(('AssetChecker',)))
        self.assertEqual({e.capability for e in result.evidence},{'asset.validate'})
        self.assertIn('lod.analyze:unavailable',result.unchecked)
    def test_lod_only(self):
        result=self.run_agent(provider(('ai_lod_generator',)))
        self.assertEqual({e.capability for e in result.evidence},{'lod.analyze'})
        self.assertIn('asset.validate:unavailable',result.unchecked)
    def test_neither_generic_continues(self):
        result=self.run_agent(provider(()))
        self.assertEqual({e.capability for e in result.evidence},{'scene.inspect'})
        self.assertIn('asset.validate:unavailable',result.unchecked)
    def test_invalid_result(self):
        result=self.run_agent(provider(behavior=lambda n,a,r:{'wrong':True}))
        self.assertFalse(result.claims);self.assertTrue(result.errors)
    def test_capability_error_not_asset_fail(self):
        def behavior(n,a,r):raise RuntimeError('secret engine failure')
        result=self.run_agent(provider(behavior=behavior))
        self.assertFalse(result.claims);self.assertIn('実行エラー',result.answer)
        self.assertNotIn('secret',result.answer)
    def test_unsupported(self):
        result=self.run_agent(provider(behavior=lambda n,a,r:measured(n,r,None,'unsupported')))
        self.assertFalse(result.claims)
        self.assertTrue(result.evidence)
    def test_zero_evidence(self):
        def behavior(n,a,r):
            data=measured(n,r);data['findings']=[];return data
        result=self.run_agent(provider(behavior=behavior))
        self.assertFalse(result.evidence);self.assertIn('evidence_zero',result.unchecked)
    def test_llm_unavailable(self):
        class LLM:
            def __getattr__(self,name):raise AssertionError('LLM called')
        result=self.run_agent(ai_provider=LLM())
        self.assertTrue(result.claims)

    def test_llm_answer_is_evidence_based_and_read_only(self):
        class LLM:
            def __init__(self):
                self.messages=None
            def chat(self,messages):
                self.messages=messages
                return '三角形数は321です。'
        llm=LLM()
        result=self.run_agent(ai_provider=llm)
        self.assertIn('三角形数は321',result.answer)
        self.assertIn('最終判定は未実施',result.answer)
        self.assertTrue(result.claims)
        self.assertEqual(result.tool_calls,3)
        self.assertIsNotNone(llm.messages)
        self.assertIn('321',llm.messages[1]['content'])
        self.assertNotIn('execute_python',llm.messages[1]['content'])

    def test_ai_failure_is_explicit_and_keeps_evidence(self):
        class LLM:
            def chat(self,messages):
                raise RuntimeError('private api token should not be shown')
        result=self.run_agent(ai_provider=LLM())
        self.assertIn('AI回答を取得できなかった',result.answer)
        self.assertNotIn('private api token',result.answer)
        self.assertTrue(result.claims)

    def test_ai_not_called_without_evidence(self):
        class LLM:
            def chat(self,messages):
                raise AssertionError('should not be called')
        result=self.run_agent(provider(behavior=lambda n,a,r:dict(measured(n,r),findings=[])),ai_provider=LLM())
        self.assertIn('品質を判断できる観測結果がありません',result.answer)
    def test_stop_before_call(self):
        result=self.run_agent(cancelled=lambda:True)
        self.assertEqual(result.status,'cancelled');self.assertEqual(result.tool_calls,0)
    def test_stop_after_call(self):
        stopped=[False]
        def behavior(n,a,r):stopped[0]=True;return measured(n,r)
        result=self.run_agent(provider(behavior=behavior),cancelled=lambda:stopped[0])
        self.assertEqual(result.status,'cancelled');self.assertFalse(result.claims)
    def test_timeout(self):
        def behavior(n,a,r):time.sleep(.04);return measured(n,r)
        result=self.run_agent(provider(behavior=behavior),timeout_seconds=.01)
        self.assertEqual(result.status,'timeout');self.assertFalse(result.claims)
    def test_duplicate_rejected(self):
        from sona_agent_core import ToolDefinition
        definition=ToolDefinition.model_validate(definitions('AssetChecker')[0])
        bindings=[{'product':'a','definition':definition,'callback':lambda a,r:measured('asset.validate',r)}]*2
        with self.assertRaises(ValueError):CapabilityProvider({'products':[],'bindings':bindings},lambda fn:fn())
    def test_schema_mismatch(self):
        from sona_agent_core import ToolDefinition
        raw=definitions('AssetChecker')[0];raw['metadata']['capability']['contract_version']=2
        with self.assertRaises(ValueError):CapabilityProvider({'products':[],'bindings':[{'product':'a','definition':ToolDefinition.model_validate(raw),'callback':lambda a,r:{}}]},lambda fn:fn())
    def test_unknown_risk_denied(self):
        from sona_agent_core import ToolDefinition
        raw=definitions('AssetChecker')[0];raw['risks']=['unknown']
        with self.assertRaises(ValueError):CapabilityProvider({'products':[],'bindings':[{'product':'a','definition':ToolDefinition.model_validate(raw),'callback':lambda a,r:{}}]},lambda fn:fn())
    def test_write_registered_but_call_blocked(self):
        import asyncio
        from MayaAgent.scripts.protocol import AgentError
        p=provider()
        names=[d.name for d in p.search()]
        self.assertIn('lod.generate',names);self.assertIn('lod.create_plan',names)
        with self.assertRaises(AgentError):
            asyncio.run(p.call('lod.generate',{'targets':['|mesh']},'req-write-block'))
    def test_dcc_unavailable(self):
        p=CapabilityProvider({'products':[],'bindings':[]},lambda fn:fn())
        transport=SimpleNamespace(search=lambda *a,**kw:(_ for _ in ()).throw(ConnectionError()))
        with self.assertRaises(ConnectionError):attach_dcc_selection(p,transport)
        result=self.run_agent(p);self.assertFalse(result.claims);self.assertIn('grounding_unavailable',result.unchecked)
    def test_dcc_unknown_permission_fail_closed(self):
        p=CapabilityProvider({'products':[],'bindings':[]},lambda fn:fn())
        transport=SimpleNamespace(search=lambda *a,**kw:[{'tool_slug':'maya.selection'}],describe=lambda n:{'risk':'maybe_read','input_schema':{'type':'object'}})
        self.assertFalse(attach_dcc_selection(p,transport))
    def test_empty_selection(self):
        result=self.run_agent(provider(grounding=lambda:{'targets':[]}))
        self.assertFalse(result.claims);self.assertEqual(result.tool_calls,1)
    def test_bounded_evidence(self):
        result=self.run_agent(max_evidence=1)
        self.assertEqual(len(result.evidence),1);self.assertIn('evidence_limit',result.unchecked)
    def test_read_dispatch_explicit(self):
        dispatch=[]
        result=self.run_agent(provider(dispatcher=lambda fn:dispatch.append(True) or fn()))
        self.assertEqual(len(dispatch),3);self.assertTrue(result.claims)
    def test_skill_availability(self):
        p=provider(('AssetChecker',));skills=p.list_skills()
        self.assertTrue(skills[0]['available']);self.assertFalse(skills[1]['available'])
        self.assertEqual(p.load_skill('asset_checker')['capabilities'],['asset.validate'])
    def test_invalid_batch_has_no_partial_claims(self):
        def behavior(n,a,r):
            data=measured(n,r);bad=dict(data['findings'][0]);bad['status']='imagined'
            data['findings'].append(bad);return data
        result=self.run_agent(provider(behavior=behavior))
        self.assertFalse(result.claims)
    def test_outside_target_not_admitted(self):
        def behavior(n,a,r):
            data=measured(n,r);data['findings'][0]['target']='|other';return data
        self.assertFalse(self.run_agent(provider(behavior=behavior)).claims)
    def test_request_mismatch_not_admitted(self):
        def behavior(n,a,r):
            data=measured(n,r);data['findings'][0]['request_id']='old';return data
        self.assertFalse(self.run_agent(provider(behavior=behavior)).claims)
    def test_unmeasured_metric_not_admitted(self):
        self.assertFalse(self.run_agent(provider(behavior=lambda n,a,r:measured(n,r,None))).claims)
    def test_asset_fail_remains_observation(self):
        result=self.run_agent(provider(behavior=lambda n,a,r:measured(n,r,321,'fail')))
        self.assertTrue(result.claims);self.assertFalse(result.errors)
    def test_dcc_typed_selection(self):
        p=CapabilityProvider({'products':[],'bindings':[]},lambda fn:fn())
        transport=SimpleNamespace(search=lambda *a,**kw:[{'tool_slug':'maya.selection'}],
            describe=lambda n:{'risk':'read_only','input_schema':{'type':'object','additionalProperties':False}},
            call=lambda *a:{'selection':['|mesh']})
        self.assertTrue(attach_dcc_selection(p,transport))
        result=self.run_agent(p);self.assertEqual(result.tool_calls,1);self.assertIn('evidence_zero',result.unchecked)
    def test_deferred_dispatch_does_not_run_after_deadline(self):
        calls=[]
        def dispatch(fn):time.sleep(.02);return fn()
        p=provider(behavior=lambda n,a,r:calls.append(n) or measured(n,r),dispatcher=dispatch)
        result=self.run_agent(p,timeout_seconds=.005)
        self.assertEqual(result.status,'timeout');self.assertEqual(calls,[])
    def test_installer_includes_skills(self):
        import tempfile,json
        from _installer_core.installer import _copy_and_validate
        with tempfile.TemporaryDirectory() as tmp:
            _copy_and_validate(ROOT/'MayaAgent',Path(tmp)/'staging',json.loads((ROOT/'MayaAgent/tool_info.json').read_text(encoding='utf-8')))
            self.assertTrue((Path(tmp)/'staging/skills/asset_checker/skill.json').is_file())
    def test_dcc_transport_rejects_remote_and_script(self):
        from MayaAgent.scripts.dcc_transport import DccMcpAdapter,CapabilityError
        with self.assertRaises(CapabilityError):DccMcpAdapter('http://example.com:9765')
        p=CapabilityProvider({'products':[],'bindings':[]},lambda fn:fn())
        transport=SimpleNamespace(search=lambda *a,**kw:[{'tool_slug':'maya.execute_python_selection'}])
        self.assertFalse(attach_dcc_selection(p,transport))
    def test_ui_worker_uses_explicit_host(self):
        source=(ROOT/'MayaAgent/scripts/ui.py').read_text(encoding='utf-8')
        self.assertIn('create_host(cancelled=',source)
        self.assertNotIn('maya.cmds',source)
        self.assertIn('cancel_event.set()',source)
    def test_core_audit_is_used(self):
        p=provider();self.run_agent(p)
        self.assertTrue(p.audit.events)
    def test_real_discovery_to_both_facades(self):
        import types,tempfile
        from unittest.mock import patch
        spec=importlib.util.spec_from_file_location('lod_fake',ROOT/'ai_lod_generator/tests/test_scene_analyzer.py')
        # Its source imports scripts; explicitly bind LOD scripts only for fixture import.
        sys.path.insert(0,str(ROOT/'ai_lod_generator'))
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        fake=module.FakeCmds();fake.file=lambda **kw:'scene.ma'
        cmds=types.ModuleType('maya.cmds')
        for name in ('ls','objExists','nodeType','listRelatives','polyEvaluate','polyInfo','exactWorldBoundingBox','listHistory','polyUVSet','listConnections'):
            setattr(cmds,name,getattr(fake,name))
        maya=types.ModuleType('maya');maya.cmds=cmds
        api=types.ModuleType('maya.api');om=types.ModuleType('maya.api.OpenMaya');api.OpenMaya=om;maya.api=api
        with patch.dict(sys.modules,{'maya':maya,'maya.cmds':cmds,'maya.api':api,'maya.api.OpenMaya':om}),tempfile.TemporaryDirectory() as tmp:
            discovered=discover(ROOT)
            from custom_validation.store import CustomValidatorStore
            with patch.object(CustomValidatorStore,'_default_root',return_value=Path(tmp)/'absent'):
                p=CapabilityProvider(discovered,lambda fn:fn(),grounding=lambda:{'targets':['|asset']})
                result=self.run_agent(p)
        self.assertEqual({e.capability for e in result.evidence},{'asset.validate','lod.analyze'})
        triangle=next(e for e in result.evidence if e.data['metric']=='triangles')
        self.assertEqual(triangle.data['value'],300)
