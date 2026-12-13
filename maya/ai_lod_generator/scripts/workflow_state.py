"""Local three-step approval state. Pure Python; never authorizes Capability Host writes.

The UI supplies read-only source observations. Every write must re-observe sources
and call require_current(), including regeneration and human adoption.
"""
from copy import deepcopy
import hashlib
import json
from . import lod_planner

VALID_REDUCER_MODES = (
    'maya_poly_reduce',
    'standard_qem',
    'semantic_qem',
    'semantic_quad_poly_reduce',
    'semantic_edge_loop_quad',
    'compare_all',
    'quality_retriangulation',
)
SEMANTIC_REDUCER_MODES = (
    'semantic_qem',
    'semantic_quad_poly_reduce',
    'semantic_edge_loop_quad',
    'compare_all',
    'quality_retriangulation',
)


def public(value):
    if isinstance(value, dict):
        return {str(k): public(v) for k, v in value.items()
                if str(k).lower() not in ('api_token', 'api_key', 'token', 'password')}
    if isinstance(value, (list, tuple)): return [public(v) for v in value]
    return value


def fingerprint(value):
    return hashlib.sha256(json.dumps(public(value), sort_keys=True, allow_nan=False,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


def map_basis(stamp, intent, preset, settings):
    basis = {'stamp': stamp, 'intent': intent, 'preset': preset}
    ai = (settings or {}).get('ai') or {}
    keys = ('evaluation_mode', 'provider', 'planner_model', 'vision_model', 'base_url', 'host',
            'port', 'api_path', 'use_vlm', 'joint_name_mapping', 'joint_aliases')
    map_settings = {key: ai[key] for key in keys if key in ai}
    if map_settings:
        basis['map_settings'] = map_settings
    return fingerprint(basis)


class WorkflowState:
    def __init__(self):
        self.revision = 0
        self.inputs = None
        self.approved = None
        self.result_revision = None
        self.adopted = set()
        self.result_warnings = []
        self.blockers = []
        self.warnings = []

    def update(self, observations, intent, preset, settings, maps=None):
        """observations: [{source, stamp, stats}], from the same analyzed targets."""
        observations = deepcopy(list(observations))
        values = {'observations': observations, 'intent': str(intent).strip(),
                  'preset': str(preset), 'settings': public(settings), 'maps': public(maps or {})}
        if fingerprint(values) != fingerprint(self.inputs):
            self.inputs = values
            self.revision += 1
            self.approved = None
            self.result_revision = None
            self.adopted.clear()
            self.result_warnings = []
        self.blockers, self.warnings = [], []
        if not observations: self.blockers.append('STEP 1: メッシュを取得・解析してください。')
        if not values['intent']: self.blockers.append('STEP 1: 制作意図を入力してください。')
        sources = [o['source'] for o in observations]
        if len(set(sources)) != len(sources): self.blockers.append('対象メッシュが重複しています。')
        for o in observations:
            stats = o.get('stats') or {}
            if not o.get('stamp') or stats.get('triangles', 0) <= 0:
                self.blockers.append('STEP 1: 有効な解析結果がありません。')
            if stats.get('shape_count', 1) != 1:
                self.blockers.append('STEP 1: 1 Transformに1 Meshのみ対応します。')
            if any(stats.get(k, 0) for k in ('non_manifold_vertices','non_manifold_edges','lamina_faces')):
                self.blockers.append('STEP 1: 非多様体/重複面を修正して再解析してください。')
            if stats.get('has_skin_cluster') or stats.get('has_blend_shape'):
                self.warnings.append('Skin/BlendShapeはLODへ継承しません。変形品質は未評価です。')
        try:
            lod_planner.normalize_settings(settings)
            ai=dict(settings.get('ai') or {})
            if ai.get('use_vlm', False):
                # VLM is an independent final-review choice even when reduction
                # and planning use deterministic rules. Validate its consent now.
                ai['evaluation_mode']='ai_assisted'
                lod_planner.ai_config.normalize_ai_settings(ai)
        except (ValueError, TypeError, OverflowError) as exc:
            self.blockers.append('STEP 2: ' + str(exc))
        mode = settings.get('reducer_mode', 'maya_poly_reduce')
        if mode not in VALID_REDUCER_MODES:
            self.blockers.append('STEP 2: 未対応の生成方式です。')
        if mode in SEMANTIC_REDUCER_MODES:
            for o in observations:
                record = (maps or {}).get(o['source']) or {}
                expected = map_basis(o['stamp'], values['intent'], preset, settings)
                if record.get('basis') != expected or not record.get('report'):
                    self.blockers.append('STEP 2: 重要度マップが未生成/古い状態です。')
        elif maps:
            self.warnings.append('この方式ではSemantic Mapを削減コストに使用しません。')
        return self.statuses()

    def approve(self):
        if self.blockers or self.inputs is None:
            raise ValueError('\n'.join(self.blockers) or 'STEP 1から準備してください。')
        self.approved = {'revision': self.revision, 'fingerprint': fingerprint(self.inputs)}
        return deepcopy(self.approved)

    def require_current(self, ticket=None):
        if self.blockers or not self.approved or self.approved['revision'] != self.revision:
            raise ValueError('生成計画が未承認/古い状態です。STEP 2で確認・承認してください。')
        if self.approved['fingerprint'] != fingerprint(self.inputs):
            raise ValueError('生成計画が変更されています。再承認してください。')
        if ticket is not None and ticket != self.approved:
            raise ValueError('古い生成結果です。現行計画で再生成してください。')
        return deepcopy(self.approved)

    def record_results(self, ticket, warnings=()):
        self.require_current(ticket)
        self.result_revision = self.revision
        self.result_warnings = list(warnings)
        self.adopted.clear()

    def adopt(self, identifiers, ticket):
        self.require_current(ticket)
        if self.result_revision != self.revision:
            raise ValueError('現行計画の生成結果がありません。')
        self.adopted.update(identifiers)

    def statuses(self):
        prep_errors = any(b.startswith('STEP 1') or b.startswith('対象') for b in self.blockers)
        prep = 'not_started' if not self.inputs or not self.inputs['observations'] else (
            'warning' if prep_errors or self.warnings else 'complete')
        design = 'warning' if self.blockers else ('complete' if self.approved else 'needs_review')
        result = 'not_started'
        if self.result_revision == self.revision:
            result = 'warning' if self.result_warnings else ('complete' if self.adopted else 'needs_review')
        elif self.approved: result = 'needs_review'
        return [prep, design, result]
