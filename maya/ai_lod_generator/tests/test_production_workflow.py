import unittest
from copy import deepcopy
from contextlib import nullcontext
from unittest.mock import Mock, patch
from scripts import production_workflow as workflow, lod_planner, phase3_vlm, evaluator
from scripts.workflow_state import WorkflowState


class ProductionTests(unittest.TestCase):
    def setUp(self):
        self.obs={'source':'|mesh','stamp':'a','stats':{'triangles':100}}
        self.settings={'reducer_mode':'maya_poly_reduce','ai':{'use_vlm':False},'workflow_capture_previews':False}
        self.state=WorkflowState();self.state.update([self.obs],'protect face','custom',self.settings);self.state.approve()
        self.report={'meshes':[{'source':'|mesh','source_stats':{},'output_group':'group','lods':[
            {'level':i,'selected_node':'lod%d'%i,'selected_metrics':{'score':90,'target_error':0,
              'numeric_status':'measured','numeric':{'quality_score':80}},'selected_candidate':'target'}
            for i in (1,2,3)]}]}
    def run_generation(self, **kwargs):
        with patch.object(workflow.source_observation,'observe',return_value=self.obs), \
             patch.object(workflow,'_undo_transaction',side_effect=nullcontext), \
             patch.object(workflow.facade,'generate_lods',return_value=deepcopy(self.report)) as engine:
            result=workflow.generate(self.state,self.settings,**kwargs)
            return result, engine.call_args
    def test_unapproved_never_writes(self):
        self.state.approved=None
        with patch.object(workflow.source_observation,'observe',return_value=self.obs), \
             patch.object(workflow.facade,'generate_lods') as engine:
            with self.assertRaises(ValueError): workflow.generate(self.state,self.settings)
            engine.assert_not_called()
    def test_stale_geometry_never_writes(self):
        obs=dict(self.obs,stamp='different')
        with patch.object(workflow.source_observation,'observe',return_value=obs), \
             patch.object(workflow.facade,'generate_lods') as engine:
            with self.assertRaises(ValueError): workflow.generate(self.state,self.settings)
            engine.assert_not_called()
    def test_vlm_off_never_contacts_client(self):
        with patch.object(phase3_vlm,'LMStudioClient') as client:
            result,args=self.run_generation()
            client.assert_not_called()
        self.assertEqual(args.kwargs['selection'], ['|mesh'])
        self.assertTrue(all(l['numeric_status']=='measured' for _,l in workflow.rows(result)))
        self.assertEqual(result['meshes'][0]['lods'][0]['vlm_review']['status'],'skipped')
        self.assertFalse(result['adoption'])
    def test_vlm_on_even_with_rule_based_geometry(self):
        self.settings['ai']['use_vlm']=True;self.settings['ai']['vision_model']='vision'
        self.state.update([self.obs],'protect face','custom',self.settings);self.state.approve()
        visual={'preview_paths':{'front':{'source':'s.png','candidate':'c.png'}},'view_count':1,'errors':[]}
        client=Mock();client.chat_json.return_value={'acceptable':False,'quality_score':.3,'issues':['shape'],'reason':'broken'}
        with patch.object(workflow.phase3_maya_metrics,'capture_multiview_silhouette',return_value=visual), \
             patch.object(phase3_vlm,'LMStudioClient',return_value=client), \
             patch.object(phase3_vlm,'image_data_url',return_value='data:image/png;base64,test'):
            result,args=self.run_generation()
        self.assertEqual(client.chat_json.call_count,3)
        self.assertFalse(args.args[0]['ai']['use_vlm'])
        self.assertTrue(result['meshes'][0]['lods'][0]['quality_warnings'])
        self.assertEqual(result['meshes'][0]['lods'][0]['vlm_review']['status'],'pass')
    def test_vlm_failure_does_not_fake_pass(self):
        self.settings['ai']['use_vlm']=True;self.state.update([self.obs],'protect face','custom',self.settings);self.state.approve()
        with patch.object(workflow.phase3_maya_metrics,'capture_multiview_silhouette',side_effect=RuntimeError('viewport')):
            result,_=self.run_generation()
        self.assertEqual(result['meshes'][0]['lods'][0]['vlm_review']['status'],'skipped')
        self.assertTrue(result['meshes'][0]['lods'][0]['quality_warnings'])
    def test_selective_generation_plan(self):
        self.assertEqual([l['level'] for l in lod_planner.build_plan({'lod_levels':[2]})['levels']],[2])
        result,args=self.run_generation(levels=[2])
        self.assertEqual(args.args[0]['lod_levels'],(2,))
    def test_incomplete_images_do_not_call_model(self):
        client=Mock()
        result=phase3_vlm.review_candidate('intent','qem',1,{'preview_paths':{'front':{'source':'s'}}},
                                 {'evaluation_mode':'ai_assisted','use_vlm':True},client)
        self.assertEqual(result['status'],'skipped');client.chat_json.assert_not_called()
    def test_numeric_failure_not_pass(self):
        with patch.object(workflow.phase3_maya_metrics,'evaluate_pair',side_effect=RuntimeError('UV')):
            result=evaluator.add_numeric_quality('s','c',{'score':90})
        self.assertEqual(result['numeric_status'],'failed')
    def test_actual_geometry_quality_changes_candidate_score(self):
        with patch.object(workflow.phase3_maya_metrics,'evaluate_pair',return_value={'metrics':{'quality_score':30}}):
            result=evaluator.add_numeric_quality('s','c',{'score':90})
        self.assertEqual(result['score'],30)
        self.assertEqual(result['basic_score'],90)
    def test_invalid_vlm_boolean_does_not_pass(self):
        client=Mock();client.chat_json.return_value={'acceptable':'false','quality_score':.8,'issues':[],'reason':'bad'}
        visual={'preview_paths':{'front':{'source':'s.png','candidate':'c.png'}}}
        with patch.object(phase3_vlm,'image_data_url',return_value='image'):
            result=phase3_vlm.review_candidate('intent','qem',1,visual,
                      {'evaluation_mode':'ai_assisted','use_vlm':True,'vision_model':'v'},client)
        self.assertEqual(result['status'],'failed')
    def test_research_csv_keeps_vlm_failure(self):
        from scripts import phase3_export
        report={'scenarios':[{'attempts':[{'results':[{'vlm_review':{'status':'failed','reason':'offline','model':'v'},
                    'visual_evaluation':{'preview_paths':{'front':{}}}}]}]}]}
        row=phase3_export._flatten_rows(report)[0]
        self.assertEqual(row['vlm_status'],'failed');self.assertEqual(row['vlm_reason'],'offline')
        self.assertEqual(row['vlm_model'],'v');self.assertEqual(row['vlm_views'],'front')

    def test_missing_use_vlm_key_defaults_to_false_and_never_sends_images(self):
        # Regression for #168: evaluation_mode='ai_assisted' without use_vlm key must not invoke VLM.
        client = Mock()
        visual = {'preview_paths': {'front': {'source': 's.png', 'candidate': 'c.png'}}, 'view_count': 1, 'errors': []}
        review = phase3_vlm.review_candidate('intent', 'qem', 1, visual, {'evaluation_mode': 'ai_assisted'}, client)
        self.assertEqual(review['status'], 'skipped')
        client.chat_json.assert_not_called()

        self.settings = {'reducer_mode': 'maya_poly_reduce', 'ai': {'evaluation_mode': 'ai_assisted'}, 'workflow_capture_previews': True}
        self.state.update([self.obs], 'protect face', 'custom', self.settings)
        self.state.approve()
        with patch.object(workflow.phase3_maya_metrics, 'capture_multiview_silhouette', return_value=visual), \
             patch.object(phase3_vlm, 'LMStudioClient') as vlm_client:
            result, _ = self.run_generation()
            vlm_client.assert_not_called()
        self.assertTrue(all(l['vlm_review']['status'] == 'skipped' for _, l in workflow.rows(result)))
        self.assertTrue(all(l['vlm_review']['requested'] is False for _, l in workflow.rows(result)))

    def test_facade_default_tool_version_matches_tool_info_json(self):
        import json
        from pathlib import Path
        from scripts import facade
        tool_info = json.loads((Path(__file__).resolve().parents[1] / 'tool_info.json').read_text(encoding='utf-8'))
        captured = {}
        def fake_generate(settings, selection=None, progress=None, tool_version=None):
            captured['tool_version'] = tool_version
            return {'version': tool_version, 'meshes': []}
        with patch.object(facade, '_POLY_GENERATE', side_effect=fake_generate):
            report = facade.generate_lods({'reducer_mode': 'maya_poly_reduce'}, selection=['|mesh'])
        self.assertEqual(captured['tool_version'], tool_info['version'])
        self.assertEqual(report['version'], tool_info['version'])


if __name__ == '__main__': unittest.main()
