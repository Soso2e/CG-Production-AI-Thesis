import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from scripts import phase3_runner, phase3_maya_metrics, phase3_vlm, phase3_export


class ResearchVisionTests(unittest.TestCase):
    def test_review_uses_images_before_optional_cleanup(self):
        directory=Path(tempfile.mkdtemp(prefix='sona_ai_lod_phase3_views_'))
        source=directory/'source.png';candidate=directory/'candidate.png'
        source.write_bytes(b'fixture');candidate.write_bytes(b'fixture')
        def evaluate(**kwargs):
            self.assertTrue(kwargs['capture_multiview']);self.assertTrue(kwargs['keep_images'])
            return {'metrics':{'quality_score':75},'pose_evaluation':{'status':'skipped'},
                    'visual_evaluation':{'preview_paths':{'front':{'source':str(source),'candidate':str(candidate)}},
                                         'preview_directory':str(directory)}}
        def review(**kwargs):
            self.assertTrue(source.exists());self.assertTrue(candidate.exists())
            self.assertIn('front',kwargs['visual_evaluation']['preview_paths'])
            return {'status':'pass','acceptable':False,'quality_score':.3,'reason':'shape','model':'v'}
        output={'meshes':[{'source':'source','method':'semantic_qem','lods':[
                           {'selected_node':'lod','level':1,'target_remaining_ratio':.5}]}]}
        try:
            with patch.object(phase3_maya_metrics,'evaluate_pair',side_effect=evaluate), \
                 patch.object(phase3_vlm,'review_candidate',side_effect=review) as reviewed:
                results=phase3_runner._evaluate_phase2_output(output,'intent',[],
                        {'evaluation_mode':'ai_assisted','use_vlm':True},False,False)
            reviewed.assert_called_once();self.assertFalse(directory.exists())
            self.assertNotIn('preview_paths',results[0]['visual_evaluation'])
            self.assertEqual(results[0]['vlm_review']['views'],['front'])
            csv=phase3_export._flatten_rows({'scenarios':[{'attempts':[{'results':results}]}]})
            self.assertEqual(csv[0]['vlm_views'],'front');self.assertFalse(csv[0]['vlm_acceptable'])
        finally:
            if directory.exists(): phase3_maya_metrics.cleanup_visual_images({'preview_directory':str(directory)})
    def test_cleanup_rejects_unowned_directory(self):
        with tempfile.TemporaryDirectory(prefix='unowned_') as directory:
            marker=Path(directory)/'preserve';marker.write_text('keep')
            self.assertFalse(phase3_maya_metrics.cleanup_visual_images({'preview_directory':directory}))
            self.assertTrue(marker.exists())
    def test_config_failure_retains_failed_status(self):
        visual={'preview_paths':{'front':{'source':'s','candidate':'c'}}}
        result=phase3_vlm.review_candidate('intent','qem',1,visual,
               {'evaluation_mode':'ai_assisted','use_vlm':True,'base_url':'https://example.com/v1'},Mock())
        self.assertEqual(result['status'],'failed')


if __name__=='__main__': unittest.main()
