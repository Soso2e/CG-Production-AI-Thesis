"""UI非依存LOD Facade。既存Analyzer/Planner/Generator/Evaluatorを再利用。"""
from __future__ import annotations
from pathlib import Path
import hashlib
import json
import uuid
from . import scene_analyzer, lod_planner, candidate_generator, phase2_generator, phase3_maya_metrics


def _default_tool_version() -> str:
    try:
        info = json.loads((Path(__file__).resolve().parents[1] / "tool_info.json").read_text(encoding="utf-8"))
        version = str(info.get("version") or "").strip()
        if version:
            return version
    except Exception:
        pass
    return "0.10.0"

# UIのPhase2 patchがmodule関数を差し替えても再帰しない固定Engine参照。
_POLY_GENERATE = candidate_generator.generate_lods

def _json(value):
    return json.loads(json.dumps(value, allow_nan=False))

def _stamp(stats):
    cmds = scene_analyzer._cmds()
    identity = cmds.ls(stats['transform'], uuid=True) or []
    scene = cmds.file(query=True, sceneName=True)
    payload = {'uuid': identity, 'scene': scene, 'stats': stats}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, allow_nan=False).encode()).hexdigest()

def _finding(target, metric, value, request_id, *, status='measured', unit=None, conditions=None):
    return {'target': target, 'source': 'lod.analyze', 'metric': metric, 'value': value,
            'unit': unit, 'status': status, 'conditions': conditions or {}, 'request_id': request_id}

def analyze(targets, request_id='local'):
    meshes = scene_analyzer.resolve_mesh_transforms(targets)
    if not meshes:
        return {'findings': [], 'meshes': [], 'unchecked': ['no_mesh'], 'request_id': request_id}
    results, findings, unchecked = [], [], []
    for mesh in meshes:
        stats = scene_analyzer.analyze_mesh(mesh, strict=True)
        results.append(stats)
        for metric, unit in [('triangles','triangles'),('vertices','vertices'),('faces','faces'),
                             ('material_count','count'),('non_manifold_vertices','count'),
                             ('non_manifold_edges','count'),('lamina_faces','count')]:
            findings.append(_finding(mesh, metric, stats[metric], request_id, unit=unit,
                                     conditions={'scope':'explicit_targets','method':'Maya cmds'}))
        for metric in ('skin_deformation_error','lod_readiness','visual_quality'):
            findings.append(_finding(mesh, metric, None, request_id, status='skipped',
                            conditions={'reason':'not measured by mesh analysis'}))
            unchecked.append(mesh+':'+metric)
    return {'meshes':results,'findings':findings,'unchecked':unchecked,'request_id':request_id}

def create_plan(targets, settings=None, request_id='local'):
    values = dict(settings or {})
    # Public planning stays local and makes no LLM/network request.
    values['ai'] = {**values.get('ai',{}), 'evaluation_mode':'rule_based'}
    observed=analyze(targets, request_id)
    plans=[]
    for stats in observed['meshes']:
        plans.append({'plan_id':str(uuid.uuid4()),'source':stats['transform'],
            'source_stamp':_stamp(stats),'settings':lod_planner.public_plan(lod_planner.normalize_settings(values)),
            'plan':lod_planner.public_plan(lod_planner.build_plan(values)),
            'reducer_mode':values.get('reducer_mode','maya_poly_reduce'),
            'conditions':{'source_non_destructive':True,'skin_transfer':'unsupported','blendshape_transfer':'unsupported'}})
    return {'plans':plans,'findings':observed['findings'],'unchecked':observed['unchecked'],'request_id':request_id}

def generate_lods(settings, selection=None, progress=None, tool_version=None):
    """単体UIの従来経路。Host approval APIではない。"""
    resolved_version = _default_tool_version() if tool_version is None else tool_version
    if settings.get('reducer_mode','maya_poly_reduce')=='maya_poly_reduce':
        return _POLY_GENERATE(settings,selection=selection,progress=progress,tool_version=resolved_version)
    return phase2_generator.generate_lods(settings,selection=selection,progress=progress,tool_version=resolved_version)

def generate(approved_plan, request_id='local', *, authorize=None):
    # authorization comes only from a trusted Host injection, never JSON input.
    if authorize is None:
        raise PermissionError('Phase 6 Host approval/verification is required')
    source=approved_plan['source']
    current=scene_analyzer.analyze_mesh(source, strict=True)
    if _stamp(current)!=approved_plan['source_stamp']:
        raise ValueError('source/plan mismatch; create a new preview')
    if _json(lod_planner.public_plan(lod_planner.build_plan(approved_plan['settings']))) != _json(approved_plan['plan']):
        raise ValueError('plan/settings mismatch')
    if not authorize(_json(approved_plan)):
        raise PermissionError('Host approval denied')
    if current['has_skin_cluster'] or current['has_blend_shape']:
        return {'report':None,'findings':[], 'unchecked':['skin_or_blendshape_transfer_unsupported'], 'request_id':request_id}
    settings=_json(approved_plan['settings'])
    settings['reducer_mode']=approved_plan['reducer_mode']
    output=generate_lods(settings,selection=[source])
    return {'report':output,'findings':[], 'unchecked':['skin_deformation_error'], 'request_id':request_id}

def evaluate(source, candidate, request_id='local'):
    # Capability is numeric only: no Playblast/camera/viewport/selection mutation.
    # Risk remains conservative safe_write: existing image evaluator is not verified READ_ONLY.
    result=phase3_maya_metrics.evaluate_pair(source,candidate,capture_multiview=False,keep_images=False)
    findings=[]
    for metric,value in result['metrics'].items():
        if isinstance(value,dict):
            actual=value.get('value')
            status=value.get('status','skipped' if actual is None else 'measured')
        else:
            actual=value;status='skipped' if value is None else 'measured'
        findings.append({'target':candidate,'source':'lod.evaluate','metric':metric,'value':actual,
            'unit':None,'conditions':{'source_mesh':source,'method':'existing Phase 3 metrics',
                'approximation':'maximum 512 sampled vertices; not exact surface distance'},
            'status':status,'request_id':request_id})
    return {'report':result,'findings':findings,'unchecked':['silhouette','skin_deformation_error'], 'request_id':request_id}
