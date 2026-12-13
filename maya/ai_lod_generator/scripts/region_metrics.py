"""Deterministic surface samples and importance-weighted source region errors.

Uses closest points on real Maya triangles, not nearest-vertex distances. Finite
samples are approximate; untouched areas and pose errors remain unmeasured.
"""
import math
from .reducers.mesh_quality import distribution


def _mesh(node):
    import maya.api.OpenMaya as om
    selected=om.MSelectionList();selected.add(node)
    path=selected.getDagPath(0)
    if path.apiType()==om.MFn.kTransform:path.extendToShape()
    return om.MFnMesh(path)


def _distance(point,mesh):
    import maya.api.OpenMaya as om
    nearest,_=mesh.getClosestPoint(point,om.MSpace.kWorld)
    return (point-nearest).length()


def surface_pair(source,candidate,limit=256):
    import maya.api.OpenMaya as om
    a,b=_mesh(source),_mesh(candidate)
    def samples(mesh):
        step=max(1,math.ceil(mesh.numPolygons/limit))
        points=mesh.getPoints(om.MSpace.kWorld)
        return [om.MPoint(sum(points[v].x for v in ids)/len(ids),sum(points[v].y for v in ids)/len(ids),
                         sum(points[v].z for v in ids)/len(ids))
                for ids in (mesh.getPolygonVertices(i) for i in range(0,mesh.numPolygons,step))]
    forward=[_distance(p,b) for p in samples(a)];reverse=[_distance(p,a) for p in samples(b)]
    return {'status':'measured','method':'bidirectional polygon-centroid to closest triangle, sampled',
            'source_to_candidate':distribution(forward),'candidate_to_source':distribution(reverse),
            'symmetric_mean':(sum(forward)/len(forward)+sum(reverse)/len(reverse))/2 if forward and reverse else None,
            'maximum':max(forward+reverse,default=None),'sample_limit_per_direction':limit,'unit':'scene_units'}


def evaluate(source,candidate,report,limit=256):
    import maya.api.OpenMaya as om
    a,b=_mesh(source),_mesh(candidate)
    points=a.getPoints(om.MSpace.kWorld)
    importance=report.get('semantic_map',{}).get('channels',{}).get('semantic_importance',[])
    if len(importance)!=a.numPolygons:return {'status':'failed','reason':'stale semantic face count'}
    regions=[]
    for region in report.get('regions',[]):
        faces=region.get('face_indices') or []
        if faces: regions.append((region.get('id','region'),faces))
    for region in report.get('detected_regions',[]):
        if region.get('decision')=='approved': regions.append((region['id'],region.get('face_indices',[])))
    # Backward-compatible public region records may only contain face_count.
    if not regions:
        regions=[('importance_nonzero',[i for i,w in enumerate(importance) if w>.15])]
    output={}
    for name,faces in regions:
        valid=sorted(set(int(f) for f in faces if 0<=int(f)<a.numPolygons))
        sample=valid[::max(1,math.ceil(len(valid)/limit))]
        errors=[];weights=[]
        for face in sample:
            ids=a.getPolygonVertices(face)
            center=om.MPoint(sum(points[v].x for v in ids)/len(ids),sum(points[v].y for v in ids)/len(ids),
                            sum(points[v].z for v in ids)/len(ids))
            errors.append(_distance(center,b));weights.append(max(0,importance[face]))
        output[name]={'status':'measured' if sample else 'not_detected','sample_count':len(sample),
                      'face_count':len(valid),'surface_distance':distribution(errors),
                      'importance_weighted_mean':sum(e*w for e,w in zip(errors,weights))/sum(weights) if sum(weights) else None,
                      'boundary_retention':{'status':'not_measured'}}
    return {'status':'measured','regions':output,'method':'source polygon centroid -> closest candidate triangle',
            'sample_limit_per_region':limit,'unit':'scene_units','skin_deformation_error':{'status':'not_measured'}}
