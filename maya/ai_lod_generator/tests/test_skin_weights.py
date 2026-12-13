import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from semantic.skin_weights import project_weights, joint_semantics
from semantic.map_builder import build_face_map, project_faces_to_components


class SkinWeightsTests(unittest.TestCase):
    def setUp(self):
        self.joints = [{'uuid': 'A', 'path': '|root|L_arm', 'physical_index': 0, 'logical_index': 7},
                       {'uuid': 'B', 'path': '|root|L_elbow', 'physical_index': 1, 'logical_index': 2}]
        self.faces = [[0, 1, 2], [1, 2, 3]]

    def test_transition_and_physical_order(self):
        data = project_weights(self.joints, [[1, 0], [1, 0], [1, 0], [0, 1]], self.faces)
        self.assertEqual(data['dominant_influence'], ['A', 'A'])
        self.assertEqual(data['deformation_importance'][0], 0)
        self.assertEqual(data['deformation_importance'][1], 1)
        self.assertEqual(data['face_weight_distribution'][1], {'A': 2/3, 'B': 1/3})
        self.assertEqual(data['regions'][1]['face_indices'], [1])

    def test_uniform_root_and_tiny_weights(self):
        data = project_weights(self.joints, [[1, 1e-9]] * 4, self.faces)
        self.assertEqual(data['deformation_importance'], [0, 0])
        self.assertEqual(data['regions'][1]['face_indices'], [])

    def test_unknown_and_mapping(self):
        self.assertEqual(joint_semantics('|rig|J123')['label'], 'unknown')
        self.assertEqual(joint_semantics('|rig|LeftArm')['label'], 'left_arm')
        self.assertEqual(joint_semantics('|x', 'id', {'id': 'left_hand'})['source'], 'manual')
        self.assertEqual(joint_semantics('|left_brazo', aliases={'arm': ['brazo']})['label'], 'left_arm')

    def test_changed_weights_change_map_and_override_can_lower(self):
        a = project_weights(self.joints, [[1, 0]] * 4, self.faces)
        b = project_weights(self.joints, [[1, 0], [.5, .5], [0, 1], [0, 1]], self.faces)
        self.assertNotEqual(a['deformation_importance'], b['deformation_importance'])
        result = build_face_map(2, b['regions'], {}, {'deformation_importance': {0: .01}}, b['deformation_importance'])
        self.assertEqual(result['channels']['deformation_importance'][0], .01)
        projected = project_faces_to_components(b['deformation_importance'], dict(enumerate(self.faces)), {0:[0],1:[1]}, 4, 2)
        self.assertGreater(projected['edge_values'][0], 0)

    def test_reject_invalid_and_unweighted(self):
        with self.assertRaises(ValueError): project_weights(self.joints, [[float('nan'), 0]], [[0]])
        with self.assertRaises(ValueError): project_weights(self.joints, [[1]], [[0]])
        self.assertEqual(project_weights(self.joints, [[0,0]], [[0]])['dominant_influence'], [None])

    def test_broad_joint_cannot_overprotect(self):
        data = project_weights(self.joints, [[1,0]]*4, self.faces)
        plan = {'priority_regions':[{'region_id':'joint:A', 'weights':{'deformation_importance':1, 'semantic_importance':1}}]}
        result = build_face_map(2, data['regions'], plan, deformation_importance=data['deformation_importance'])
        self.assertLess(max(result['channels']['semantic_importance']), .1)
        self.assertLess(max(result['channels']['deformation_importance']), .1)
