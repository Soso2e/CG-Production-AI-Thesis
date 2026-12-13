import unittest
from unittest.mock import patch
from scripts import phase2_runtime
from scripts.reducers import qem_core as qem


def full_neighbors(self, vertex):
    return {b if a==vertex else a for a,b in self.edge_faces if a==vertex or b==vertex}


def original_flip_check(self,a,b,position):
    removed=self.edge_faces.get(qem._edge(a,b),set())
    for face_id in self.vertex_faces[a].union(self.vertex_faces[b]):
        if face_id in removed or face_id not in self.faces: continue
        old=self.faces[face_id];old_normal=qem._triangle_normal(self.points,old)
        new=tuple(a if vertex==b else vertex for vertex in old)
        if len(set(new))<3: continue
        points=list(self.points);points[a]=position
        normal=qem._triangle_normal(points,new)
        if qem._length(normal)<=1.e-12 or qem._dot(old_normal,normal)<self.min_normal_dot: return True
    return False


def fixture():
    size=6
    points=[(x/size,y/size,.03*((x+y)%3)) for y in range(size+1) for x in range(size+1)]
    faces=[]
    for y in range(size):
        for x in range(size):
            a=y*(size+1)+x;b=a+1;c=a+size+1;d=c+1
            faces.extend([(a,b,c),(b,d,c)])
    return points,faces


class LocalTopologyTests(unittest.TestCase):
    def setUp(self): phase2_runtime._install_qem_safety()
    def test_adjacency_matches_full_scan_after_every_lod(self):
        points,faces=fixture();engine=qem.ProgressiveQEM(points,faces)
        for target in (50,30,10):
            engine.simplify_to_face_count(target)
            for vertex in range(len(points)):
                self.assertEqual(engine._neighbors(vertex),full_neighbors(engine,vertex))
    def compare(self, semantic):
        points,faces=fixture()
        settings={}
        if semantic:
            settings={'vertex_channels':{'semantic_importance':[float(i%7==0) for i in range(len(points))]},
                      'protected_edges':{'uv':[(0,1),(7,8)],'material':[(14,15)]}}
        actual=qem.simplify_progressive(points,faces,{1:36,2:18,3:7},**settings)
        with patch.object(qem.ProgressiveQEM,'_neighbors',full_neighbors), \
             patch.object(qem.ProgressiveQEM,'_would_flip',original_flip_check):
            reference=qem.simplify_progressive(points,faces,{1:36,2:18,3:7},**settings)
        self.assertEqual(actual,reference)  # vertices/faces/members/costs/full collapse history
    def test_standard_full_history_identical(self): self.compare(False)
    def test_semantic_protected_full_history_identical(self): self.compare(True)


if __name__=='__main__': unittest.main()
