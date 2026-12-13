"""Read-only, full geometry/attribute freshness checks for local plan approval."""
from . import facade, scene_analyzer, workflow_state


def observe(source):
    import maya.api.OpenMaya as om
    stats = scene_analyzer.analyze_mesh(source, strict=True)
    selection = om.MSelectionList(); selection.add(source)
    path = selection.getDagPath(0); path.extendToShape()
    mesh = om.MFnMesh(path)
    from .semantic.skin_weights import signature
    uv_data = []
    for name in mesh.getUVSetNames():
        uv_data.append([name, [list(x) for x in mesh.getUVs(name)],
                        [list(x) for x in mesh.getAssignedUVs(name)]])
    shaders, assignments = mesh.getConnectedShaders(path.instanceNumber())
    stamp = workflow_state.fingerprint({
        'identity_stats_scene': facade._stamp(stats),
        'points': [[p.x, p.y, p.z] for p in mesh.getPoints(om.MSpace.kWorld)],
        'topology': [list(x) for x in mesh.getVertices()],
        'normals': [[n.x, n.y, n.z] for n in mesh.getNormals(om.MSpace.kWorld)],
        'uv': uv_data, 'materials': [om.MFnDependencyNode(s).name() for s in shaders],
        'assignments': list(assignments),
        'skin_weights': signature(source),
        'colors': [[name, [[c.r, c.g, c.b, c.a] for c in mesh.getColors(name)]]
                   for name in mesh.getColorSetNames()],
    })
    return {'source': source, 'stamp': stamp, 'stats': stats}
