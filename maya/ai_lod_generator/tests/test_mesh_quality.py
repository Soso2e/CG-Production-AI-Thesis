import math
import random
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from reducers.mesh_quality import triangle_quality,measure
from reducers.quality_retriangulation import improve
from reducers import qem_core


class MeshQualityTests(unittest.TestCase):
    def fixture(self):
        return {'vertices':[[0,0,0],[2,0,0],[2,1,0],[0,2,0]],'faces':[[0,1,3],[1,2,3]],'vertex_channels':{}}

    def test_equilateral_and_degenerate(self):
        q,a,_,_=triangle_quality((0,0,0),(1,0,0),(.5,math.sqrt(3)/2,0))
        self.assertAlmostEqual(q,1);self.assertAlmostEqual(a,1)
        self.assertIsNone(triangle_quality((0,0,0),(1,0,0),(2,0,0))[1])

    def test_flip_improves_quality_without_movement_or_budget_change(self):
        source=self.fixture();out=improve(source)
        quality=out['quality_retriangulation']
        self.assertEqual(quality['flip_count'],1)
        self.assertGreater(quality['after']['triangle_quality']['minimum'],quality['before']['triangle_quality']['minimum'])
        self.assertEqual(out['vertices'],source['vertices']);self.assertEqual(len(out['faces']),len(source['faces']))
        self.assertEqual(quality['after']['non_manifold_edges'],0)

    def test_feature_lock_and_semantic_discontinuity(self):
        source=self.fixture()
        self.assertEqual(improve(source,[1])['faces'],source['faces'])
        source['vertex_channels']={'semantic_importance':[0,0,1,1]}
        self.assertEqual(improve(source)['faces'],source['faces'])

    def test_curved_patch_does_not_flatten(self):
        source=self.fixture();source['vertices'][2][2]=1
        self.assertEqual(improve(source)['faces'],source['faces'])

    def test_convex_patch_mean_and_minimum_never_regress(self):
        rng=random.Random(42)
        for _ in range(30):
            angles=sorted(rng.uniform(0,2*math.pi) for _ in range(4))
            source={'vertices':[[math.cos(a),math.sin(a),0] for a in angles],
                    'faces':[[0,1,3],[1,2,3]],'vertex_channels':{}}
            result=improve(source)['quality_retriangulation']
            for statistic in ('minimum','mean'):
                self.assertGreaterEqual(result['after']['triangle_quality'][statistic]+1e-12,
                                        result['before']['triangle_quality'][statistic])

    def test_cancel_and_determinism(self):
        with self.assertRaises(RuntimeError):improve(self.fixture(),cancel=lambda:True)
        self.assertEqual(improve(self.fixture()),improve(self.fixture()))

    def test_qem_cooperative_cancel_and_noop_equivalence(self):
        data=self.fixture()
        with self.assertRaisesRegex(RuntimeError,'cancelled'):
            qem_core.simplify_progressive(data['vertices'],data['faces'],{1:2},cancel=lambda:True)
        a=qem_core.simplify_progressive(data['vertices'],data['faces'],{1:2})
        b=qem_core.simplify_progressive(data['vertices'],data['faces'],{1:2},cancel=lambda:False)
        self.assertEqual(a,b)

    def test_topology_defects_are_independent(self):
        data=measure([[0,0,0],[1,0,0],[0,1,0],[0,-1,0]],[[0,1,2],[0,1,2],[0,1,3],[0,0,1]])
        self.assertEqual(data['degenerate_faces'],1);self.assertEqual(data['duplicate_faces'],1)
        self.assertGreater(data['non_manifold_edges'],0)
        self.assertEqual(data['self_intersection']['status'],'not_measured')
