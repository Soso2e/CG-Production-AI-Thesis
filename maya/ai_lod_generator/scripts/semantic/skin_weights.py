"""Read-only Maya skin extraction and deterministic, pose-independent risk estimates.

Risk measures weight transitions, not measured deformation error. No skin transfer.
Dense API reads are chunked; physical influence order is never a logical index.
"""
import hashlib
import json
import math
import re


def joint_semantics(path, uuid='', mapping=None, aliases=None):
    mapping = mapping or {}
    for key in (uuid, path):
        if key and key in mapping:
            return {'label': str(mapping[key]), 'confidence': 1.0, 'source': 'manual'}
    short = path.rsplit('|', 1)[-1].rsplit(':', 1)[-1]
    tokens = re.sub(r'([a-z])([A-Z])', r'\1_\2', short).lower()
    words = set(re.findall(r'[a-z]+', tokens))
    names = {'head': ('head',), 'neck': ('neck',), 'torso': ('spine', 'chest', 'torso'),
             'arm': ('arm', 'elbow', 'shoulder', 'forearm'), 'hand': ('hand', 'wrist'),
             'leg': ('leg', 'thigh', 'knee', 'calf', 'hip'), 'foot': ('foot', 'ankle', 'toe')}
    for label, extra in (aliases or {}).items():
        names[str(label)] = tuple(str(x).lower() for x in extra)
    matches = [label for label, options in names.items() if words.intersection(options)]
    if len(matches) != 1:
        return {'label': 'unknown', 'confidence': 0.0, 'source': 'name_heuristic'}
    side = 'left_' if words.intersection(('left', 'l')) else ('right_' if words.intersection(('right', 'r')) else '')
    return {'label': side + matches[0], 'confidence': .7, 'source': 'name_heuristic'}


def project_weights(influences, vertex_weights, face_vertices, epsilon=1e-5, region_threshold=.05):
    """Use L1 variation along polygon edges plus local mixing (0..1).

    Uniform single-influence regions have zero risk, even when driven by root.
    Uniform mixed weights have limited risk (.25); transitions dominate the map.
    Joint membership and deformation risk remain independent data.
    """
    count = len(influences)
    rows = []
    for row in vertex_weights:
        if len(row) != count or any(not math.isfinite(float(w)) or float(w) < 0 for w in row):
            raise ValueError('Invalid skin weight dimensions/values')
        values = [float(w) if float(w) >= epsilon else 0.0 for w in row]
        total = sum(values)
        rows.append([w / total for w in values] if total else [0.0] * count)
    risks, distributions, dominant, gradients, mixing = [], [], [], [], []
    memberships = [[] for _ in influences]
    for face_index, vertices in enumerate(face_vertices):
        if not vertices or any(v < 0 or v >= len(rows) for v in vertices):
            raise ValueError('Invalid skin face vertices')
        means = [sum(rows[v][i] for v in vertices) / len(vertices) for i in range(count)]
        gradient = max(.5 * sum(abs(a-b) for a, b in zip(rows[v], rows[vertices[(j+1) % len(vertices)]]))
                       for j, v in enumerate(vertices))
        mix = sum(1.0 - max(rows[v], default=0.0) if sum(rows[v]) else 0.0 for v in vertices) / len(vertices)
        gradients.append(gradient); mixing.append(mix)
        risks.append(min(1.0, gradient + .5 * mix))
        distributions.append({str(influences[i]['uuid']): w for i, w in enumerate(means) if w >= epsilon})
        dominant.append(str(influences[max(range(count), key=lambda i: means[i])]['uuid']) if count and max(means) else None)
        for i, w in enumerate(means):
            if w >= region_threshold: memberships[i].append(face_index)
    regions = []
    for i, influence in enumerate(influences):
        semantics = influence.get('semantics') or joint_semantics(influence['path'], influence['uuid'])
        regions.append({'id': 'joint:' + influence['uuid'], 'label': influence['path'] + ' ' + semantics['label'],
                        'source': 'skin_influence', 'face_indices': memberships[i],
                        'metadata': dict(influence, semantics=semantics, requires_projection=False,
                                         whole_object=len(memberships[i]) == len(face_vertices))})
    return {'regions': regions, 'deformation_importance': risks, 'dominant_influence': dominant,
            'face_weight_distribution': distributions, 'weight_gradient': gradients, 'weight_mixing': mixing}


def read_skin(transform, mapping=None, aliases=None, chunk_size=2048, cancel=None, project=True):
    import maya.cmds as cmds
    import maya.api.OpenMaya as om
    import maya.api.OpenMayaAnim as oma
    selected = om.MSelectionList(); selected.add(transform)
    path = selected.getDagPath(0)
    if path.apiType() == om.MFn.kTransform: path.extendToShape()
    mesh = om.MFnMesh(path)
    history = cmds.listHistory(path.fullPathName(), pruneDagObjects=True) or []
    candidates = list(dict.fromkeys(n for n in history if cmds.nodeType(n) == 'skinCluster'))
    base = {'status': 'not_skinned', 'candidates': candidates, 'regions': [],
            'deformation_importance': [], 'has_blend_shape': any(cmds.nodeType(n) == 'blendShape' for n in history)}
    if not candidates: return base
    # Multiple deformers cannot be combined as if weights belonged to one skin.
    if len(candidates) != 1:
        return dict(base, status='ambiguous', reason='Multiple skinClusters in mesh history; explicit selection required')
    selected = om.MSelectionList(); selected.add(candidates[0])
    skin = oma.MFnSkinCluster(selected.getDependNode(0))
    influences = []
    for physical, joint in enumerate(skin.influenceObjects()):
        node = om.MFnDependencyNode(joint.node())
        uuid = node.uuid().asString()
        influences.append({'path': joint.fullPathName(), 'uuid': uuid, 'physical_index': physical,
                           'logical_index': int(skin.indexForInfluenceObject(joint)),
                           'semantics': joint_semantics(joint.fullPathName(), uuid, mapping, aliases)})
    weights = []
    digest = hashlib.sha256()
    for start in range(0, mesh.numVertices, chunk_size):
        if cancel and cancel(): raise RuntimeError('Skin analysis cancelled')
        component = om.MFnSingleIndexedComponent()
        obj = component.create(om.MFn.kMeshVertComponent)
        component.addElements(range(start, min(start + chunk_size, mesh.numVertices)))
        flat, width = skin.getWeights(path, obj)
        if width != len(influences) or len(flat) != component.elementCount * width:
            raise ValueError('Maya returned inconsistent influence dimensions')
        data = list(flat)
        digest.update(json.dumps(data, allow_nan=False, separators=(',', ':')).encode())
        if project:
            weights.extend(data[i:i+width] for i in range(0, len(data), width))
    identity = dict(status='measured', skin_cluster=candidates[0], influences=influences,
                    weight_digest=digest.hexdigest(), skin_uuid=om.MFnDependencyNode(skin.object()).uuid().asString())
    if not project:
        return dict(base, **identity)
    faces = []
    it = om.MItMeshPolygon(path)
    while not it.isDone():
        faces.append(list(it.getVertices())); it.next()
    result = dict(base)
    result.update(identity)
    result.update(project_weights(influences, weights, faces),
                  vertex_count=mesh.numVertices,
                  limitation='Weight-transition proxy only; skin transfer and pose deformation error unsupported')
    return result


def signature(transform):
    """Include actual weights in freshness even when current posed points are identical."""
    data = read_skin(transform, project=False)
    return {k: data.get(k) for k in ('status', 'candidates', 'skin_uuid', 'influences', 'weight_digest')}
