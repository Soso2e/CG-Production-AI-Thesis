"""Reviewable detected regions, common map composition and explicit exclusions."""
from copy import deepcopy
from . import map_builder


def record(report, detection):
    result=deepcopy(report)
    if 'region_review_base' not in result:
        result['region_review_base']=deepcopy(result['semantic_map'])
    regions=result.setdefault('detected_regions',[])
    item=deepcopy(detection)
    item.update(id='detected:%d' % len(regions), decision='pending', importance=.9)
    regions.append(item)
    return result


def compose(report, adjacency):
    result=deepcopy(report)
    base=deepcopy(result.get('region_review_base',result['semantic_map']))
    channels=base['channels']
    for region in result.get('detected_regions',[]):
        if region.get('decision') != 'approved': continue
        if region.get('status') not in ('detected','manual'): continue
        value=float(region.get('importance',.9))
        if not 0 <= value <= 1: raise ValueError('Region importance must be 0..1')
        for raw in region.get('face_indices',[]):
            face=int(raw)
            if not 0 <= face < base['face_count']: raise ValueError('Region face outside source')
            # Skin analysis already occupies deformation channel. A semantic
            # concept does not supply evidence of pose deformation risk.
            channels['semantic_importance'][face]=max(channels['semantic_importance'][face], value)
    # Explicit face overrides always win, including lowering protection.
    for override in result['semantic_map'].get('manual_overrides',[]):
        base=map_builder.apply_face_override(base,override['channel'],[override['face']],override['value'])
    for channel,values in base['channels'].items():
        base['channel_summaries'][channel]=map_builder._summary(values)
        stats=result['source_stats']
        base.setdefault('component_projection',{})[channel]=map_builder.project_faces_to_components(
            values,adjacency['face_vertices'],adjacency['face_edges'],stats['vertices'],stats['edges'])
    result['semantic_map']=base
    return result
