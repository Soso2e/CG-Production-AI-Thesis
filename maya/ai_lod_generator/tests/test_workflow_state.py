import unittest
from copy import deepcopy
from scripts.workflow_state import WorkflowState, fingerprint, public


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.state = WorkflowState()
        self.obs = [{'source': '|mesh', 'stamp': 'geometry_a', 'stats': {'triangles': 200}}]
        self.settings = {'remaining_ratios': {1: .5, 2: .25, 3: .1}, 'reducer_mode': 'maya_poly_reduce'}
    def update(self, **kwargs):
        return self.state.update(kwargs.get('observations', self.obs), kwargs.get('intent','protect face'),
                                 'custom', kwargs.get('settings', self.settings), kwargs.get('maps'))
    def test_no_mesh_is_never_ready(self):
        self.update(observations=[])
        with self.assertRaises(ValueError): self.state.approve()
    def test_selection_does_not_authorize(self):
        self.update()
        self.assertEqual(self.state.statuses(), ['complete','needs_review','not_started'])
        with self.assertRaises(ValueError): self.state.require_current()
    def test_empty_intent(self):
        self.update(intent='')
        with self.assertRaises(ValueError): self.state.approve()
    def test_non_monotonic_ratios(self):
        self.settings['remaining_ratios'][3] = .6
        self.update()
        with self.assertRaises(ValueError): self.state.approve()
    def test_analysis_failure_not_zero(self):
        self.obs[0]['stats']['triangles'] = 0
        self.update()
        with self.assertRaises(ValueError): self.state.approve()
    def test_each_upstream_change_invalidates(self):
        for kind in ('geometry','intent','preserve','vlm','weights','scene','targets'):
            s = WorkflowState(); obs=deepcopy(self.obs); values=deepcopy(self.settings)
            s.update(obs, 'intent', 'custom', values); ticket=s.approve()
            if kind in ('geometry','scene'): obs[0]['stamp'] = kind
            elif kind == 'targets': obs.append({'source':'|other','stamp':'b','stats':{'triangles':100}})
            elif kind == 'preserve': values['preserve']={'uv_border':False}
            elif kind == 'vlm': values['ai']={'use_vlm':True}
            elif kind == 'weights': values['semantic_channel_weights']={'semantic_importance':2}
            s.update(obs, 'new' if kind=='intent' else 'intent', 'custom', values)
            with self.assertRaises(ValueError): s.require_current(ticket)
    def test_unchanged_update_retains_approval(self):
        self.update(); ticket=self.state.approve(); self.update()
        self.assertEqual(ticket, self.state.require_current())
    def test_map_needs_correct_provenance(self):
        self.settings['reducer_mode']='semantic_qem'
        self.update()
        with self.assertRaises(ValueError): self.state.approve()
        maps={'|mesh':{'basis':fingerprint({'stamp':'geometry_a','intent':'protect face','preset':'custom'}),
                       'report':{'semantic_map':{'channels':{'x':[.5]}}}}}
        self.update(maps=maps); ticket=self.state.approve()
        maps['|mesh']['report']['semantic_map']['channels']['x']=[1.0]
        self.update(maps=maps)
        with self.assertRaises(ValueError): self.state.require_current(ticket)
    def test_results_require_human_adoption(self):
        self.update(); ticket=self.state.approve()
        self.state.record_results(ticket)
        self.assertEqual(self.state.statuses()[2], 'needs_review')
        self.state.adopt(['LOD1'],ticket)
        self.assertEqual(self.state.statuses()[2], 'complete')
    def test_warning_remains_after_adoption(self):
        self.update(); ticket=self.state.approve()
        self.state.record_results(ticket,['VLM failed']);self.state.adopt(['LOD1'],ticket)
        self.assertEqual(self.state.statuses()[2], 'warning')
    def test_reopen_has_no_approval(self):
        self.update(); self.state.approve()
        with self.assertRaises(ValueError): WorkflowState().require_current()
    def test_secret_free(self):
        self.assertEqual(public({'ai':{'api_token':'secret','use_vlm':False}}), {'ai':{'use_vlm':False}})
    def test_topology_blocker_and_rig_warning(self):
        self.obs[0]['stats']['has_skin_cluster']=True; self.update()
        self.assertTrue(self.state.warnings); self.state.approve()
        self.obs[0]['stats']['non_manifold_edges']=1;self.update()
        with self.assertRaises(ValueError): self.state.approve()
    def test_vlm_requires_remote_consent_even_in_rule_mode(self):
        self.settings['ai']={'evaluation_mode':'rule_based','use_vlm':True,'base_url':'https://example.com/v1'}
        self.update()
        with self.assertRaises(ValueError): self.state.approve()
        self.settings['ai']['allow_remote_endpoint']=True; self.update();self.state.approve()


if __name__ == '__main__': unittest.main()
