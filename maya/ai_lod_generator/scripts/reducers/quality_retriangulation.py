"""Experimental topology optimization after a semantic reduction seed.

Distinct connectivity operation: flip interior diagonals to improve minimum
triangle quality. Vertex positions/count/importance never move. Not isotropic
remeshing, animation retopology, or a guarantee of global intersection freedom.
"""
from copy import deepcopy
from . import qem_core as q
from .mesh_quality import triangle_quality,measure


def improve(snapshot, locked_vertices=(), passes=3, min_quality=.02, cancel=None):
    result=deepcopy(snapshot)
    points=result['vertices'];faces=[tuple(f) for f in result['faces']]
    locked=set(locked_vertices);flips=[]
    before=measure(points,faces)
    for iteration in range(passes):
        owners={}
        for face_id,face in enumerate(faces):
            for j in range(3): owners.setdefault(q._edge(face[j],face[(j+1)%3]),[]).append(face_id)
        occupied=set();changed=0
        for index,(edge,ids) in enumerate(sorted(owners.items())):
            if cancel and index%64==0 and cancel(): raise RuntimeError('Retriangulation cancelled')
            if len(ids)!=2 or any(i in occupied for i in ids): continue
            a,b=edge;left,right=ids
            f,g=faces[left],faces[right]
            c=next(v for v in f if v not in edge);d=next(v for v in g if v not in edge)
            if len({a,b,c,d})!=4 or locked.intersection((a,b,c,d)) or q._edge(c,d) in owners: continue
            # Same polygon winding across the shared diagonal.
            if any(f[j]==a and f[(j+1)%3]==b for j in range(3)):
                new=((c,d,b),(d,c,a))
            else: new=((c,d,a),(d,c,b))
            old_normals=[q._triangle_normal(points,t) for t in (f,g)]
            if q._dot(old_normals[0],old_normals[1]) < .999: continue  # near-planar patch only
            if any(q._dot(q._triangle_normal(points,t),old_normals[0]) < .999 for t in new): continue
            # A convex near-planar quad has the same support surface after flip.
            # Enforce patch area conservation too, excluding concave replacement.
            old_values=[triangle_quality(*(points[v] for v in t)) for t in (f,g)]
            new_values=[triangle_quality(*(points[v] for v in t)) for t in new]
            old_area=sum(v[2] for v in old_values);new_area=sum(v[2] for v in new_values)
            if abs(old_area-new_area) > max(1e-12,old_area*1e-5): continue
            if min(v[0] for v in new_values) <= max(min_quality,min(v[0] for v in old_values)+1e-6): continue
            if sum(v[0] for v in new_values) < sum(v[0] for v in old_values): continue
            # Do not cross an importance discontinuity, regardless of reducer.
            if any(max(values[v] for v in (a,b,c,d))-min(values[v] for v in (a,b,c,d)) > .15
                   for values in result.get('vertex_channels',{}).values()): continue
            faces[left],faces[right]=new;occupied.update(ids);changed+=1
            owners[q._edge(c,d)]=[left,right]
            flips.append({'pass':iteration,'old_edge':list(edge),'new_edge':[c,d]})
        if not changed: break
    result['faces']=[list(f) for f in faces]
    result['quality_retriangulation']={'status':'experimental','flips':flips,'flip_count':len(flips),
        'before':before,'after':measure(points,faces),'vertices_moved':0,
        'limitations':['Near-planar patches only','No global self-intersection test','Not animation retopology']}
    return result
