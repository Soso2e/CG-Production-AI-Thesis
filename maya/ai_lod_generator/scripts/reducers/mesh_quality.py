"""Independent triangle/edge/valence distributions; no combined quality verdict."""
import math
from collections import Counter
from .qem_core import _v_sub, _cross, _length


def triangle_quality(a,b,c):
    lengths=[_length(_v_sub(x,y)) for x,y in ((a,b),(b,c),(c,a))]
    area=.5*_length(_cross(_v_sub(b,a),_v_sub(c,a)))
    quality=4*math.sqrt(3)*area/max(1e-30,sum(x*x for x in lengths))
    radius=2*area/max(1e-30,sum(lengths))
    aspect=max(lengths)/max(1e-30,2*math.sqrt(3)*radius) if area > 1e-15 else None
    return quality,aspect,area,lengths


def distribution(values):
    data=sorted(float(v) for v in values if v is not None and math.isfinite(v))
    if not data: return {'count':0,'minimum':None,'p05':None,'median':None,'p95':None,'maximum':None,'mean':None,'cv':None}
    mean=sum(data)/len(data)
    return {'count':len(data),'minimum':data[0],'p05':data[int((len(data)-1)*.05)],
            'median':data[len(data)//2],'p95':data[int((len(data)-1)*.95)],'maximum':data[-1],
            'mean':mean,'cv':math.sqrt(sum((v-mean)**2 for v in data)/len(data))/mean if mean else None}


def measure(vertices,faces):
    quality=[];aspects=[];areas=[];edges={};neighbors=[set() for _ in vertices];owners=Counter();duplicates=Counter()
    degenerate=0
    for face in faces:
        if len(face)!=3: raise ValueError('Triangle metrics require triangulated input')
        q,a,area,lengths=triangle_quality(*(vertices[v] for v in face))
        quality.append(q);aspects.append(a);areas.append(area)
        degenerate += int(area <= 1e-15 or len(set(face))<3)
        duplicates[tuple(sorted(face))]+=1
        for j,v in enumerate(face):
            w=face[(j+1)%3];edge=tuple(sorted((v,w)))
            owners[edge]+=1;edges[edge]=lengths[j];neighbors[v].add(w);neighbors[w].add(v)
    return {'triangle_quality':distribution(quality),'aspect_ratio':distribution(aspects),
            'triangle_area':distribution(areas),'edge_length':distribution(edges.values()),
            'vertex_valence':distribution(len(v) for v in neighbors),
            'valence_histogram':dict(Counter(len(v) for v in neighbors)),
            'sliver_ratio':sum(q<.1 for q in quality)/max(1,len(faces)),
            'degenerate_faces':degenerate,'duplicate_faces':sum(n-1 for n in duplicates.values()),
            'non_manifold_edges':sum(n>2 for n in owners.values()),
            'self_intersection':{'status':'not_measured'},
            'definitions':{'quality':'4 sqrt(3) area / sum(edge_length_squared), equilateral=1',
                           'aspect_ratio':'longest_edge / (2 sqrt(3) inradius), equilateral=1',
                           'sliver':'triangle_quality < 0.1'}}
