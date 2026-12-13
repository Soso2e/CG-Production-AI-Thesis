"""Local dense masks -> visible Maya polygon IDs. No LLM command execution.

CPU orthographic rasterization provides exact camera/pixel/face/depth alignment.
It is a diagnostic shaded render, not a textured Maya viewport render.
"""
import math
from collections import defaultdict

VIEWS = {'front': (0, 1, 2, 1), 'back': (0, 1, 2, -1),
         'left': (2, 1, 0, -1), 'right': (2, 1, 0, 1),
         'top': (0, 2, 1, 1), 'bottom': (0, 2, 1, -1)}


def rasterize(vertices, triangles, polygon_ids, view='front', size=128, cancel=None):
    if view not in VIEWS or not 16 <= size <= 1024:
        raise ValueError('Unsupported orthographic view/resolution')
    if len(triangles) != len(polygon_ids) or not vertices:
        raise ValueError('Invalid triangle/polygon mapping')
    u, v, depth_axis, sign = VIEWS[view]
    low = [min(p[a] for p in vertices) for a in range(3)]
    high = [max(p[a] for p in vertices) for a in range(3)]
    center = [(a+b)/2 for a,b in zip(low,high)]
    span = max(high[u]-low[u], high[v]-low[v], 1e-8) * 1.1
    points = [((p[u]-center[u])*sign/span*size + size/2,
               size/2-(p[v]-center[v])/span*size, p[depth_axis]*sign) for p in vertices]
    faces = [-1] * (size*size); depths = [-math.inf] * len(faces)
    rgb = [(25,25,25)] * len(faces)
    for index, (triangle, polygon) in enumerate(zip(triangles, polygon_ids)):
        if cancel and index % 128 == 0 and cancel(): raise RuntimeError('Region render cancelled')
        a,b,c = [points[i] for i in triangle]
        den = (b[1]-c[1])*(a[0]-c[0])+(c[0]-b[0])*(a[1]-c[1])
        if abs(den) < 1e-12: continue
        # Two-sided depth-tested raster. Back-facing surfaces are not extrapolated
        # through nearer polygons; closed models always resolve nearest surface.
        shade = int(90 + 150 * min(1, abs(den) / (sum((a[k]-b[k])**2 for k in (0,1,2)) + 1e-8)))
        for y in range(max(0,math.floor(min(a[1],b[1],c[1]))), min(size-1,math.ceil(max(a[1],b[1],c[1])))+1):
            for x in range(max(0,math.floor(min(a[0],b[0],c[0]))), min(size-1,math.ceil(max(a[0],b[0],c[0])))+1):
                px,py = x+.5,y+.5
                w0 = ((b[1]-c[1])*(px-c[0])+(c[0]-b[0])*(py-c[1]))/den
                w1 = ((c[1]-a[1])*(px-c[0])+(a[0]-c[0])*(py-c[1]))/den
                w2 = 1-w0-w1
                if min(w0,w1,w2) < -1e-8: continue
                depth = w0*a[2]+w1*b[2]+w2*c[2]; slot=y*size+x
                if depth > depths[slot]:
                    depths[slot]=depth; faces[slot]=int(polygon); rgb[slot]=(shade,shade,shade)
    return {'view':view,'width':size,'height':size,'face_ids':faces,
            'depth':[d if math.isfinite(d) else None for d in depths], 'rgb':rgb,
            'camera':{'projection':'orthographic','center':center,'span':span,'axes':[u,v,depth_axis,sign],
                      'pixel_origin':'top_left','sample':'pixel_center','surface':'nearest_two_sided'}}


def fuse_masks(views, masks, face_count, threshold=.65, minimum_pixels=3):
    """Per-view normalized votes: a large image never outweighs other views.

    BBoxes and text are rejected: every mask must be a dense aligned probability
    array. Unseen faces stay unknown, not negative detections.
    """
    if len(views) != len(masks): raise ValueError('Each view requires one dense mask')
    scores = defaultdict(list); visible = set()
    for view, mask in zip(views,masks):
        if not isinstance(mask, (list,tuple)) or len(mask) != len(view['face_ids']):
            raise ValueError('Dense mask required at render resolution; bbox/text is not a mask')
        samples = defaultdict(list)
        for face, raw in zip(view['face_ids'],mask):
            value=float(raw)
            if not math.isfinite(value) or not 0 <= value <= 1: raise ValueError('Invalid mask probability')
            if face >= 0:
                if face >= face_count: raise ValueError('Face ID outside source topology')
                visible.add(face); samples[face].append(value)
        for face, values in samples.items():
            if len(values) >= minimum_pixels: scores[face].append(sum(values)/len(values))
    confidence = {face:sum(values)/len(values) for face,values in scores.items()}
    conflicts = sorted(face for face,values in scores.items() if max(values)-min(values) > .5)
    accepted = sorted(face for face,score in confidence.items() if score >= threshold and face not in conflicts)
    return {'face_indices':accepted, 'face_confidence':confidence, 'conflict_faces':conflicts,
            'unknown_faces':sorted(set(range(face_count))-set(scores)),
            'visible_faces':sorted(visible), 'coverage':len(scores)/max(1,face_count),
            'status':'detected' if accepted else ('low_confidence' if scores else 'not_detected'),
            'confidence':sum(confidence[f] for f in accepted)/len(accepted) if accepted else 0.0}


def region_accuracy(predicted, truth, face_count, observed=None):
    p,t=set(predicted),set(truth)
    if any(f < 0 or f >= face_count for f in p|t): raise ValueError('Invalid ground truth face')
    return {'face_iou':len(p&t)/len(p|t) if p|t else None,
            'precision':len(p&t)/len(p) if p else None, 'recall':len(p&t)/len(t) if t else None,
            'coverage':len(set(observed or []))/max(1,face_count), 'ground_truth_faces':len(t)}


def render_mesh(source, views=('front','back','left','right'), size=128, cancel=None):
    import maya.api.OpenMaya as om
    sel=om.MSelectionList(); sel.add(source)
    path=sel.getDagPath(0)
    if path.apiType()==om.MFn.kTransform: path.extendToShape()
    mesh=om.MFnMesh(path)
    vertices=[(p.x,p.y,p.z) for p in mesh.getPoints(om.MSpace.kWorld)]
    counts,flat=mesh.getTriangles()
    triangles=[tuple(flat[i:i+3]) for i in range(0,len(flat),3)]
    polygons=[face for face,count in enumerate(counts) for _ in range(count)]
    return [rasterize(vertices,triangles,polygons,view,size,cancel) for view in views]


class LocalCLIPSeg:
    """Optional cached safetensors model only; no downloads, remote code or API.

    Dependencies must be supplied in a compatible Python runtime by the user.
    Mask probabilities are uncalibrated model outputs, not accuracy certificates.
    """
    def __init__(self, model='CIDAS/clipseg-rd64-refined'):
        import torch
        from transformers import CLIPSegProcessor, CLIPSegForImageSegmentation
        self.torch=torch
        self.processor=CLIPSegProcessor.from_pretrained(model, local_files_only=True, trust_remote_code=False)
        self.model=CLIPSegForImageSegmentation.from_pretrained(model, local_files_only=True,
                                                            trust_remote_code=False, use_safetensors=True).eval()
        self.model_id=model

    def segment(self, view, prompt):
        from PIL import Image
        image=Image.new('RGB',(view['width'],view['height'])); image.putdata(view['rgb'])
        inputs=self.processor(text=[prompt],images=[image],padding=True,return_tensors='pt')
        with self.torch.inference_mode():
            logits=self.model(**inputs).logits
            logits=logits.reshape(1,1,*logits.shape[-2:])
            resized=self.torch.nn.functional.interpolate(logits, size=(view['height'],view['width']),
                                                        mode='bilinear',align_corners=False)
            return resized.sigmoid().flatten().tolist()


def detect(source, label, provider=None, views=('front','back','left','right'), size=128, cancel=None):
    if provider is None:
        try: provider=LocalCLIPSeg()
        except (ImportError,OSError,RuntimeError) as exc:
            return {'status':'model_unavailable','reason':type(exc).__name__ + ': cached CLIPSeg/runtime unavailable',
                    'face_indices':[], 'confidence':0.0,'source':'vision_segmentation', 'label':label}
    rendered=render_mesh(source,views,size,cancel)
    masks=[]
    for view in rendered:
        if cancel and cancel(): raise RuntimeError('Region detection cancelled')
        masks.append(provider.segment(view,label))
    import maya.cmds as cmds
    result=fuse_masks(rendered,masks,int(cmds.polyEvaluate(source,face=True)))
    result.update(label=label,source='vision_segmentation',model=provider.model_id,
                  views=[{k:v for k,v in view.items() if k in ('view','width','height','camera')} for view in rendered])
    return result
