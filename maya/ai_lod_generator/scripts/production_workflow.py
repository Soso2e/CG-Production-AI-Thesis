"""Approved normal generation, optional visual review and explicit human adoption.

Reuses Facade/Phase 2/Phase 3; no alternative reducer or Capability authorization.
"""
from copy import deepcopy
from contextlib import contextmanager
from . import facade, lod_planner, phase3_maya_metrics, phase3_vlm, source_observation
from . import region_quality, run_log, workflow_state
from .semantic import contract


def rows(report):
    return [(mesh, lod) for mesh in (report or {}).get('meshes', []) for lod in mesh.get('lods', [])]


def verify(state, settings, ticket=None):
    inputs = state.inputs
    if not inputs: raise ValueError('STEP 1でメッシュを取得してください。')
    current = [source_observation.observe(o['source']) for o in inputs['observations']]
    state.update(current, inputs['intent'], inputs['preset'], settings, inputs['maps'])
    return state.require_current(ticket)


def quality_warnings(metrics, numeric, review, visual, reducer, rig=False):
    """Review heuristics, not a certification of rendered/UV/skin quality."""
    warnings = []
    topology=numeric.get('topology_quality') or {}
    if topology.get('sliver_ratio',0) > .05: warnings.append('Triangle Quality < 0.1の細長い三角形が5%超')
    if topology.get('degenerate_faces',0) or topology.get('non_manifold_edges',0):
        warnings.append('独立Topology評価で縮退/非多様体Edgeを検出')
    if metrics.get('target_error', 1) > .03: warnings.append('目標残存率未達（差3ポイント超）')
    if metrics.get('topology_issue_count', 0): warnings.append('Topology問題あり')
    if metrics.get('numeric_status') != 'measured': warnings.append('数値品質未測定/失敗')
    # Thresholds flag the observed baseline failures; sampled vertex errors and
    # seam/boundary counts do not measure surface or UV layout correctness.
    for key, threshold, text in (
        ('hausdorff_distance', .2, '形状距離の近似が大きい'),
        ('normal_difference', .25, '法線差の近似が大きい'),
        ('uv_seam_error', .5, 'UV境界数の差が大きい'),
        ('material_boundary_error', .5, 'Material境界数の差が大きい')):
        if numeric.get(key) is not None and numeric[key] > threshold: warnings.append(text)
    if reducer.get('fallback_count', 0): warnings.append('polyReduce保護flagのfallbackあり')
    if rig: warnings.append('Skin/BlendShape転送・変形品質は非対応')
    if visual.get('errors'): warnings.append('画像比較は失敗/一部のみ成功')
    if review.get('status') == 'failed': warnings.append('VLM検証失敗: ' + review.get('reason',''))
    if review.get('status') == 'pass' and not review.get('acceptable'):
        warnings.append('VLMが品質問題を指摘: ' + review.get('reason',''))
    if review.get('requested') and review.get('status') == 'skipped':
        warnings.append('VLM検証未実施: ' + review.get('reason',''))
    return warnings


@contextmanager
def _undo_transaction():
    import maya.cmds as cmds
    # Keep cancellation cleanup in the same undo transaction as generation.
    cmds.undoInfo(openChunk=True,chunkName='AI LOD Approved Generation')
    try:
        yield
    finally:
        cmds.undoInfo(closeChunk=True)


def generate(state, settings, progress=None, levels=None, previous=None, tool_version=None, run_context=None):
    resolved_version = facade._default_tool_version() if tool_version is None else tool_version
    ticket=verify(state,settings)
    with _undo_transaction():
        output = _generate(state,settings,progress,levels,previous,resolved_version,_ticket=ticket)
    save_run_report(state, settings, output, resolved_version, run_context)
    return output


def save_run_report(state, settings, output, tool_version, run_context=None):
    """Always write the detailed local JSON report; never fail the generation."""
    context = dict(run_context or {})
    try:
        maps = {s: m.get('report') for s, m in (state.inputs or {}).get('maps', {}).items() if m.get('report')}
        report = run_log.build(output, settings, maps, run_id=context.get('run_id', ''),
                               run_code=context.get('run_code', ''), tool_version=tool_version,
                               intent=(state.inputs or {}).get('intent', ''), preset=(state.inputs or {}).get('preset', ''),
                               baseline_label=context.get('baseline_label', ''))
        try:
            from . import importance_evidence
            evidence_path = run_log.evidence_dir(report, context.get('report_dir'))
            evidence_errors = importance_evidence.save(evidence_path, output, maps)
            report['importance_evidence'] = {'path': str(evidence_path), 'errors': evidence_errors}
        except Exception as exc:
            report['importance_evidence'] = {'errors': ['%s: %s' % (type(exc).__name__, exc)]}
        output['importance_evidence'] = report['importance_evidence']
        output['run_report_path'] = run_log.save(report, context.get('report_dir'))
        output['run_report_summary'] = report['summary']
        output['run_report_telemetry'] = run_log.telemetry_metrics(report)
    except Exception as exc:  # logging must not break LOD generation
        output['run_report_error'] = '%s: %s' % (type(exc).__name__, exc)


def _region_evaluation(mesh, lod, semantic, caches):
    document = (semantic or {}).get('region_contract')
    if not document:
        return None, []
    try:
        cache = caches.setdefault(mesh['source'], {})
        evaluation = region_quality.evaluate(mesh['source'], lod['selected_node'], document, source_cache=cache)
        evaluation['method'] = mesh.get('method')
        # The approved map is part of the approval fingerprint: never mutate it.
        # The run report attaches evaluations to a copy of the contract.
        return evaluation, region_quality.warnings_for(evaluation, contract.partition_regions(document))
    except Exception as exc:
        return {'status': 'failed', 'reason': '%s: %s' % (type(exc).__name__, exc)}, ['部位別評価に失敗: %s' % exc]


def _generate(state, settings, progress=None, levels=None, previous=None, tool_version=None, _ticket=None):
    resolved_version = facade._default_tool_version() if tool_version is None else tool_version
    ticket = _ticket if _ticket is not None else verify(state, settings)
    chosen = lod_planner.requested_levels({'lod_levels': levels or (1,2,3)})
    if previous and previous.get('approval') != ticket:
        # Old results remain available for comparison, but are not carried into
        # an updated plan as if they had been produced with current settings.
        previous = None
    runtime = deepcopy(settings)
    runtime['lod_levels'] = chosen
    runtime['semantic_reports'] = {s: m['report'] for s,m in state.inputs['maps'].items() if m.get('report')}
    runtime['capture_compare_previews'] = False
    runtime['ai'] = dict(settings.get('ai') or {}, use_vlm=False)
    # Keep existing LLM candidate choice; a single final VLM review per LOD is
    # controlled by STEP 3, avoiding hidden additional image calls.
    sources = [o['source'] for o in state.inputs['observations']]
    output = facade.generate_lods(runtime, selection=sources, progress=progress, tool_version=resolved_version)
    requested_vlm = bool((settings.get('ai') or {}).get('use_vlm', False))
    capture = bool(settings.get('workflow_capture_previews', True)) or requested_vlm
    total = len(rows(output))
    region_caches = {}
    for index, (mesh, lod) in enumerate(rows(output), 1):
        if progress:
            try:
                progress(index, total, '品質評価 / %s / LOD%d' % (mesh['source'],lod['level']))
            except Exception:
                # The reducer has finished, so its own error cleanup no longer
                # owns these outputs. Discard only this invocation's groups.
                import maya.cmds as cmds
                for group in {m.get('output_group') for m in output.get('meshes',[])}:
                    if group and cmds.objExists(group): cmds.delete(group)
                raise
        metrics = lod['selected_metrics']
        visual = {'preview_paths': {}, 'errors': [], 'view_count': 0, 'status': 'skipped'}
        if capture:
            try:
                visual = phase3_maya_metrics.capture_multiview_silhouette(mesh['source'], lod['selected_node'], keep_images=True)
                visual['status'] = 'measured' if visual['view_count'] else 'failed'
            except Exception as exc: visual.update(status='failed', errors=[str(exc)])
        ai_settings = dict(settings.get('ai') or {})
        ai_settings['use_vlm'] = requested_vlm
        if requested_vlm:
            ai_settings['evaluation_mode'] = 'ai_assisted'
            try:
                review = phase3_vlm.review_candidate(
                    state.inputs['intent'], mesh.get('method', 'maya_poly_reduce'),
                    lod['level'], visual, ai_settings,
                )
            except Exception as exc:
                review = {'status': 'failed', 'reason': str(exc)}
        else:
            review = {'status': 'skipped', 'reason': 'Vision review is disabled.'}
        review['requested'] = requested_vlm
        review['views'] = list(visual.get('preview_paths', {}))
        secret = str(ai_settings.get('api_token') or '')
        if secret and review.get('reason'): review['reason'] = review['reason'].replace(secret, '[redacted]')
        numeric = metrics.get('numeric') or {}
        rig = mesh.get('source_stats', {}).get('has_skin_cluster') or mesh.get('source_stats', {}).get('has_blend_shape')
        warnings = quality_warnings(metrics, numeric, review, visual, lod.get('reducer') or {}, rig)
        semantic = (state.inputs['maps'].get(mesh['source']) or {}).get('report')
        region_eval, region_warnings = _region_evaluation(mesh, lod, semantic, region_caches)
        if region_eval is not None:
            lod['region_evaluation'] = region_eval
            warnings.extend(region_warnings)
        lod.update(visual_evaluation=visual, vlm_review=review, quality_warnings=warnings,
                   numeric_status=metrics.get('numeric_status','failed'), human_adopted=False)
        lod['candidate_stamp'] = source_observation.observe(lod['selected_node'])['stamp']
    output['approval'] = ticket
    output['production_intent'] = state.inputs['intent']
    output['preset'] = state.inputs['preset']
    output['source_observations'] = workflow_state.public(state.inputs['observations'])
    output['semantic_phase1'] = workflow_state.public(state.inputs['maps'])
    output['approved_settings'] = workflow_state.public(settings)
    output['measurement_conditions'] = {
        'geometry': 'deterministic sampled vertices, up to 512; not continuous surface distance',
        'uv_material': 'boundary counts, not UV layout correctness',
        'skin': 'skipped', 'human_visual_acceptance': 'required',
    }
    output['adoption'] = []
    if previous:
        untouched = [(m,l) for m,l in rows(previous) if int(l['level']) not in chosen]
        # Merge without deleting old scene nodes; regenerate only requested LODs.
        for old_mesh, lod in untouched:
            existing = next((m for m in output['meshes'] if m['source']==old_mesh['source']
                             and m.get('method')==old_mesh.get('method')), None)
            if existing is None:
                existing = dict(old_mesh, lods=[]); output['meshes'].append(existing)
            existing['lods'].append(deepcopy(lod))
    for mesh in output['meshes']: mesh['lods'].sort(key=lambda l: l['level'])
    verify(state, settings, ticket)
    state.record_results(ticket, [w for _,l in rows(output) for w in l.get('quality_warnings',[])])
    retained = [l['selected_node'] for _,l in rows(output) if l.get('human_adopted')]
    if retained:
        state.adopt(retained, ticket)
        output['adoption'] = sorted(state.adopted)
    return output


def adopt(state, settings, report, identifiers):
    verify(state, settings, report['approval'])
    available = {l['selected_node']:l for _,l in rows(report)}
    selected = list(identifiers)
    if not selected or any(node not in available for node in selected):
        raise ValueError('採用する生成結果を選択してください。')
    verify_results(report, selected)
    state.adopt(selected, report['approval'])
    for node in selected: available[node]['human_adopted'] = True
    report['adoption'] = sorted(state.adopted)


def verify_results(report, identifiers):
    available = {l['selected_node']:l for _,l in rows(report)}
    import maya.cmds as cmds
    for node in identifiers:
        if node not in available or not cmds.objExists(node):
            raise ValueError('生成LODが削除されています。再生成してください。')
        if source_observation.observe(node)['stamp'] != available[node].get('candidate_stamp'):
            raise ValueError('生成LODが変更されています。再生成して品質を再評価してください。')
