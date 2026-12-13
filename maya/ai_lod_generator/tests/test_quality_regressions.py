import unittest
from unittest.mock import patch
from scripts import phase3_maya_metrics as metrics


class UVSeamTests(unittest.TestCase):
    def test_maya_2026_per_corner_uv_api(self):
        class Mesh:
            def currentUVSetName(self): return 'map1'
        class Edges:
            def __init__(self): self.done = False
            def isDone(self): return self.done
            def getConnectedFaces(self): return [0, 1]
            def vertexId(self, index): return index
            def next(self): self.done = True
        class Polygons:
            def setIndex(self, index): self.face = index
            def getVertices(self): return [0, 1, 2] if self.face == 0 else [1, 0, 3]
            def getUVIndex(self, corner, uv_set):
                return ([0, 1, 2] if self.face == 0 else [4, 3, 5])[corner]
        class OM:
            def MFnMesh(self, path): return Mesh()
            def MItMeshEdge(self, path): return Edges()
            def MItMeshPolygon(self, path): return Polygons()
        with patch.object(metrics, '_om', return_value=OM()), patch.object(metrics, '_dag_path'):
            self.assertEqual(metrics._uv_seam_count('source'), 1)


if __name__ == '__main__': unittest.main()
