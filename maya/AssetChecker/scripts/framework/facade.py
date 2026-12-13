"""UI/Core非依存の同期Validation Facade。Maya main threadで呼ぶ。"""
from __future__ import annotations

import threading
import time

from framework.contracts import ValidationResult, ValidationState
from framework.validators import Detail, ValidatorLoadError
from framework.scope import explicit_meshes

DEFAULT_TIME_BUDGET_SECONDS = 20.0


def _pump_ui_events() -> None:
    """Keep Maya's GUI responsive between validators when running on the main thread."""
    if threading.current_thread() is not threading.main_thread():
        return
    try:
        for mod_name in ("PySide6.QtWidgets", "PySide2.QtWidgets"):
            try:
                qt_widgets = __import__(mod_name, fromlist=["QApplication"])
                app = qt_widgets.QApplication.instance()
                if app is not None:
                    app.processEvents()
                return
            except ImportError:
                continue
    except Exception:
        return

# この集合はget_mesh_in_sceneだけで対象を列挙する既存検査に限定する。
TARGETED_TOPOLOGY = frozenset({
    'ngon', 'lamina_faces', 'nonmanifold_geometry', 'nonmanifold_edges',
    'open_edges', 'isolated_vertex', 'zero_length_edges', 'zero_area_face',
    't_vertices', 'poles',
})


def execute_validator(validator):
    """UIとFacade共通の例外/戻り値処理。Asset FAILとEngine ERRORを分離。"""
    try:
        result = validator.execute()
        if not isinstance(result, ValidationResult):
            raise TypeError('execute() は ValidationResult を返す必要があります。')
        return result
    except Exception as error:
        return ValidationResult.error('バリデータの実行中にエラーが発生しました。',
            [Detail(issue=f'{getattr(validator, "name", type(validator).__name__)}: {type(error).__name__}',
                    hint='Script Editor と実装を確認してください。')])


class TargetQuery:
    """既存SceneQueryを明示対象に制限。選択書き換えなし。"""
    def __init__(self, query, targets):
        self.query, self.targets = query, set(targets)
    def __getattr__(self, name):
        return getattr(self.query, name)
    def list_targets(self, scope, kind):
        # MayaSceneQueryの正規化を再利用。現在Selectionには依存しない。
        if hasattr(self.query, 'targets_for'):
            return self.query.targets_for(sorted(self.targets), kind)
        return [item for item in self.query.list_targets('scene', kind) if item in self.targets]


def validate_scene(validators=None, *, scope='scene', targets=(), validator_ids=None,
                   scene_query=None, store=None, request_id='local',
                   time_budget_seconds=DEFAULT_TIME_BUDGET_SECONDS, cancelled=None):
    from custom_validation.scene_query import MayaSceneQuery
    from custom_validation.schema_validator import SchemaValidator
    from custom_validation.loader import load_custom_validators
    from custom_validation.store import CustomValidatorStore
    from framework.loader import load_engine_validators
    if scope not in ('scene', 'selection'):
        raise ValueError('unsupported scope')
    if scope == 'selection' and not targets:
        return {'findings': [], 'results': [], 'unchecked': ['empty_selection'], 'request_id': request_id}
    started = time.monotonic()
    query = scene_query or MayaSceneQuery(strict=True)
    if validators is None:
        validators = load_engine_validators()
        # 読み取りでStoreのmkdir副作用を起こさない。
        if store is None:
            path = CustomValidatorStore._default_root(getattr(query, 'cmds', None))
            if path.is_dir():
                store = CustomValidatorStore(path)
        if store is not None:
            validators += load_custom_validators(store, query)
    findings, results, unchecked = [], [], []
    known = set()
    for validator in validators:
        vid = getattr(validator, 'validator_id', getattr(validator, 'module_name', validator.name))
        known.add(vid)
        if validator_ids is not None and vid not in validator_ids:
            continue
        targeted = getattr(validator, 'module_name', '').startswith('validator_library.topology.') and vid.rsplit('.', 1)[-1] in TARGETED_TOPOLOGY
        custom = isinstance(validator, SchemaValidator)
        if scope == 'selection' and not (targeted or custom or isinstance(validator, ValidatorLoadError)):
            results.append({'validator_id': vid, 'status': 'unsupported', 'targets': list(targets), 'details': [], 'scope': scope})
            unchecked.append(vid)
            continue
        if (callable(cancelled) and cancelled()) or (
            time_budget_seconds is not None and (time.monotonic() - started) >= float(time_budget_seconds)
        ):
            results.append({'validator_id': vid, 'status': 'skipped', 'targets': list(targets) if scope == 'selection' else [], 'details': [], 'scope': scope})
            unchecked.append(vid)
            continue
        _pump_ui_events()
        original_query = validator.scene_query if custom else None
        effective_scope = scope if not custom else validator.definition['scope']
        if scope == 'selection' and custom:
            validator.scene_query = TargetQuery(query, targets)
            effective_scope = 'selection'
        try:
            meshes = query.targets_for(targets, 'mesh_shape') if scope == 'selection' and targeted else None
            if meshes is not None and not meshes:
                result = None
            elif meshes is None:
                result = execute_validator(validator)
            else:
                with explicit_meshes(meshes):
                    result = execute_validator(validator)
        finally:
            if custom:
                validator.scene_query = original_query
        observations = getattr(validator, 'observations', []) if custom else []
        status = result.state.name if result else 'skipped'
        if custom and result and result.state != ValidationState.ERROR and not observations:
            status = 'skipped'
        if status in ('PENDING', 'RUNNING'):
            status = 'unchecked'
        details = [] if result is None else [
            {'asset': d.asset, 'issue': d.issue, 'hint': d.hint, 'components': list(d.components)} for d in result.details]
        results.append({'validator_id': vid, 'status': status, 'scope': effective_scope,
                        'targets': list(targets) if scope == 'selection' else [], 'details': details})
        if status in ('skipped', 'unchecked', 'ERROR'):
            unchecked.append(vid)
        if observations and status != 'ERROR':
            for observation in observations:
                findings.append({**observation, 'source': vid, 'request_id': request_id,
                                 'conditions': {**observation['conditions'], 'scope': effective_scope}})
        elif result is not None:
            # Qualitative engine outcome; no numeric measurement is invented.
            findings.append({'target': list(targets) if scope == 'selection' else 'scene',
                'source': vid, 'metric': 'validation_result', 'value': None, 'unit': None,
                'status': status.lower(), 'conditions': {'scope': effective_scope},
                'request_id': request_id, 'details': details})
    for missing in sorted(set(validator_ids or ()) - known):
        results.append({'validator_id': missing, 'status': 'ERROR', 'scope': scope,
                        'targets': list(targets), 'details': []})
        unchecked.append(missing)
    return {'findings': findings, 'results': results, 'unchecked': unchecked, 'request_id': request_id}
