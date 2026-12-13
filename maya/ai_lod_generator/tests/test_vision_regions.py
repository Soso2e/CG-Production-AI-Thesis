import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from semantic.vision_regions import rasterize,fuse_masks,region_accuracy
from semantic import map_builder,region_review
from viewport_capture import _resolve_playblast_path


class VisionRegionsTests(unittest.TestCase):
    def fixture(self):
        points=[(-1,-1,0),(1,-1,0),(0,1,0),(-1,-1,1),(1,-1,1),(0,1,1)]
        return rasterize(points,[(0,1,2),(3,4,5)],[0,1],size=32)

    def test_depth_occlusion_and_unknown_faces(self):
        view=self.fixture()
        self.assertEqual(set(view['face_ids']),{-1,1})
        result=fuse_masks([view],[[1.]*1024],2)
        self.assertEqual(result['face_indices'],[1])
        self.assertEqual(result['unknown_faces'],[0])
        self.assertEqual(result['coverage'],.5)

    def test_back_view_sees_other_side(self):
        points=[(-1,-1,0),(1,-1,0),(0,1,0),(-1,-1,1),(1,-1,1),(0,1,1)]
        view=rasterize(points,[(0,1,2),(3,4,5)],[0,1],'back',32)
        self.assertEqual(set(view['face_ids']),{-1,0})

    def test_bbox_rejected_and_view_conflicts(self):
        view=self.fixture()
        with self.assertRaises(ValueError): fuse_masks([view],[{'bbox':[0,0,10,10]}],2)
        result=fuse_masks([view,view],[[1.]*1024,[0.]*1024],2)
        self.assertEqual(result['conflict_faces'],[1]);self.assertEqual(result['face_indices'],[])

    def test_coordinate_probability_validation(self):
        view=self.fixture()
        with self.assertRaises(ValueError): fuse_masks([view],[[float('nan')]*1024],2)
        with self.assertRaises(ValueError): rasterize([(0,0,0)],[],[],size=1)
        self.assertEqual(region_accuracy([1],[1],2,[1])['face_iou'],1)
        self.assertIsNone(region_accuracy([],[],2)['precision'])

    def test_approve_exclude_and_manual_lower(self):
        base={'source_stats':{'vertices':3,'edges':3},'semantic_map':map_builder.build_face_map(1,[],{})}
        data=region_review.record(base,{'label':'face','face_indices':[0],'status':'detected','confidence':.9})
        adjacency={'face_vertices':{0:[0,1,2]},'face_edges':{0:[0,1,2]}}
        self.assertLess(region_review.compose(data,adjacency)['semantic_map']['channels']['semantic_importance'][0],.1)
        data['detected_regions'][0]['decision']='approved'
        approved=region_review.compose(data,adjacency)
        self.assertEqual(approved['semantic_map']['channels']['semantic_importance'][0],.9)
        approved['semantic_map']=map_builder.apply_face_override(approved['semantic_map'],'semantic_importance',[0],.01)
        self.assertEqual(region_review.compose(approved,adjacency)['semantic_map']['channels']['semantic_importance'][0],.01)
        data['detected_regions'][0]['decision']='excluded'
        self.assertLess(region_review.compose(data,adjacency)['semantic_map']['channels']['semantic_importance'][0],.1)

    def test_sequence_template_does_not_break_existing_preview(self):
        with tempfile.TemporaryDirectory() as directory:
            stem=str(Path(directory)/'source');real=Path(stem+'.0001.png');real.write_bytes(b'png')
            self.assertEqual(_resolve_playblast_path(stem+'.####.png',stem),str(real))
