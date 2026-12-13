"""宣言的Capability定義（capability.json + CAPABILITY.md）の読み込み。

既存・自作ツールがProvider用Pythonを書かずに、JSONの機能定義だけで
Capabilityを公開するための変換層。Scan時はJSONを読むだけでimportしない。
Risk・Schema・承認はHost（Core Policy）が所有し、ここでは権限を付与しない。
"""
from __future__ import annotations
import importlib
import json
import re
from pathlib import Path

MANIFEST_NAME = 'capability.json'
GUIDE_NAME = 'CAPABILITY.md'
MANIFEST_VERSION = 1
MAX_MANIFEST_BYTES = 256000
MAX_GUIDE_CHARS = 4000
MAX_CAPABILITIES = 32
DRAFT = 'https://json-schema.org/draft/2020-12/schema'
ID_PATTERN = re.compile(r'[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+')
ENTRY_PATTERN = re.compile(
    r'([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*):([A-Za-z_][A-Za-z0-9_]*)')
RISKS = ('read_only', 'safe_write', 'destructive_write')
FIELDS = {'id', 'version', 'description', 'risk', 'entry', 'input_schema', 'result', 'metric', 'unit',
          'selection', 'preconditions', 'verify', 'supports_undo', 'agent'}
AGENT_FIELDS = {'domains', 'keywords', 'arguments', 'when_to_use', 'verify_with'}

FINDING_SCHEMA = {'type': 'object', 'required': [
    'target', 'source', 'metric', 'value', 'unit', 'status', 'conditions', 'request_id']}
OUTPUT_SCHEMA = {'$schema': DRAFT, 'type': 'object', 'required': ['findings', 'unchecked', 'request_id'],
                 'properties': {'findings': {'type': 'array', 'maxItems': 512, 'items': FINDING_SCHEMA},
                                'unchecked': {'type': 'array', 'items': {'type': 'string'}},
                                'request_id': {'type': 'string'}}}
TARGETS_SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['targets'],
                  'properties': {'targets': {'type': 'array', 'minItems': 1, 'maxItems': 64,
                                             'items': {'type': 'string', 'minLength': 1}}}}
EMPTY_SCHEMA = {'type': 'object', 'additionalProperties': False, 'properties': {}}


def _words(value, limit=24):
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError('agent hints must be a short list')
    if not all(isinstance(item, str) and item.strip() and len(item) <= 64 for item in value):
        raise ValueError('agent hints must be short strings')
    return [item.strip() for item in value]


def normalize_agent(raw):
    """Routing hints only. They never grant permission or change risk."""
    if raw is None:
        return {}
    if not isinstance(raw, dict) or set(raw) - AGENT_FIELDS:
        raise ValueError('unknown agent field')
    result = {'domains': _words(raw.get('domains')), 'keywords': _words(raw.get('keywords'))}
    arguments = raw.get('arguments')
    if arguments is not None:
        if not isinstance(arguments, dict) or len(json.dumps(arguments, allow_nan=False)) > 2000:
            raise ValueError('agent arguments must be a small object')
        result['arguments'] = json.loads(json.dumps(arguments, allow_nan=False))
    hint = raw.get('when_to_use', '')
    if not isinstance(hint, str) or len(hint) > 500:
        raise ValueError('when_to_use must be a short string')
    if hint.strip():
        result['when_to_use'] = hint.strip()
    verify_with = raw.get('verify_with')
    if verify_with is not None:
        # 書き込み後に再観測へ使う読み取りCapabilityのID。権限は与えない。
        if not isinstance(verify_with, str) or not ID_PATTERN.fullmatch(verify_with):
            raise ValueError('verify_with must be a capability id')
        result['verify_with'] = verify_with
    return result


def read_guide(engine_root):
    """Bounded human/LLM-readable usage notes. Inert text; never evaluated."""
    path = Path(engine_root) / GUIDE_NAME
    try:
        if not path.is_file() or Path(engine_root).resolve() not in path.resolve().parents:
            return ''
        return path.read_text(encoding='utf-8', errors='replace')[:MAX_GUIDE_CHARS].strip()
    except OSError:
        return ''


def parse_manifest(path):
    """Read and validate capability.json without importing any product code."""
    path = Path(path)
    if path.stat().st_size > MAX_MANIFEST_BYTES:
        raise ValueError('manifest too large')
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.get('manifest_version') != MANIFEST_VERSION:
        raise ValueError('unsupported manifest version')
    items = data.get('capabilities')
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_CAPABILITIES:
        raise ValueError('capabilities must be a non-empty bounded list')
    parsed = []
    for item in items:
        if not isinstance(item, dict) or set(item) - FIELDS:
            raise ValueError('unknown capability field')
        name = item.get('id')
        if not isinstance(name, str) or not ID_PATTERN.fullmatch(name) or len(name) > 96:
            raise ValueError('capability id must be namespaced, e.g. rig.check_naming')
        for key in ('version', 'description'):
            if not isinstance(item.get(key), str) or not item[key].strip() or len(item[key]) > 1500:
                raise ValueError(key + ' is required')
        risk = item.get('risk')
        if risk not in RISKS:  # arbitrary_script is never declarable from a manifest.
            raise ValueError('risk must be one of ' + ', '.join(RISKS))
        entry = ENTRY_PATTERN.fullmatch(item.get('entry') or '')
        if not entry or any(part.startswith('__') for part in entry.group(1).split('.') + [entry.group(2)]):
            raise ValueError('entry must be "module:function" inside the tool scripts')
        result = item.get('result', 'findings')
        if result not in ('findings', 'value'):
            raise ValueError('result must be findings or value')
        if result == 'value' and (not isinstance(item.get('metric'), str) or not item['metric'].strip()):
            raise ValueError('result=value requires metric')
        selection = item.get('selection', 'explicit_targets')
        if selection not in ('none', 'explicit_targets'):
            raise ValueError('unknown selection')
        schema = item.get('input_schema')
        if schema is None:
            schema = TARGETS_SCHEMA if selection == 'explicit_targets' else EMPTY_SCHEMA
        if not isinstance(schema, dict) or schema.get('type') != 'object':
            raise ValueError('input_schema must be an object schema')
        if selection == 'explicit_targets' and 'targets' not in schema.get('properties', {}):
            raise ValueError('explicit_targets requires a targets property')
        preconditions = item.get('preconditions', ['Maya main thread'])
        if not isinstance(preconditions, list) or not all(isinstance(p, str) and p.strip() for p in preconditions):
            raise ValueError('preconditions must be descriptions')
        verify, undo = item.get('verify', False), item.get('supports_undo', False)
        if type(verify) is not bool or type(undo) is not bool:
            raise ValueError('verify and supports_undo must be booleans')
        unit = item.get('unit')
        if unit is not None and (not isinstance(unit, str) or len(unit) > 32):
            raise ValueError('unit must be a short string')
        metadata = {'capability': {'contract_version': 1, 'selection': selection, 'preconditions': preconditions,
                                   'verify': verify, 'supports_undo': undo, 'execution': 'sync'}}
        agent = normalize_agent(item.get('agent'))
        if agent:
            metadata['agent'] = agent
        definition = {
            'name': name, 'version': item['version'].strip(), 'description': item['description'].strip(),
            'risks': [risk], 'confirmation_mode': 'never' if risk == 'read_only' else 'always',
            'input_schema': {'$schema': DRAFT, **schema}, 'output_schema': OUTPUT_SCHEMA, 'metadata': metadata}
        parsed.append({'definition': definition, 'module': entry.group(1), 'function': entry.group(2),
                       'result': result, 'metric': (item.get('metric') or '').strip(), 'unit': unit})
    names = [p['definition']['name'] for p in parsed]
    if len(names) != len(set(names)):
        raise ValueError('duplicate capability id in manifest')
    return parsed


def _value_callback(function, name, metric, unit):
    """Adapt a legacy function returning a plain JSON value into one finding."""
    def callback(arguments, request_id):
        value = function(**arguments)
        targets = arguments.get('targets') or 'scene'
        measured = value is not None
        finding = {'target': targets, 'source': name, 'metric': metric, 'value': value, 'unit': unit,
                   'status': 'measured' if measured else 'unchecked',
                   'conditions': {'scope': 'explicit_targets' if 'targets' in arguments else 'scene'},
                   'request_id': request_id}
        return {'findings': [finding], 'unchecked': [] if measured else [metric], 'request_id': request_id}
    return callback


class ManifestProvider:
    """Same definitions()/initialize() surface as a Python capability_provider."""

    def __init__(self, parsed, namespace):
        self._parsed = parsed
        self._namespace = namespace

    def definitions(self):
        return [json.loads(json.dumps(item['definition'])) for item in self._parsed]

    def initialize(self):
        callbacks = {}
        for item in self._parsed:
            module = importlib.import_module(self._namespace + '.' + item['module'])
            function = getattr(module, item['function'], None)
            if not callable(function):
                raise ValueError('entry is not callable')
            name = item['definition']['name']
            if item['result'] == 'value':
                callbacks[name] = _value_callback(function, name, item['metric'], item['unit'])
            else:
                callbacks[name] = (lambda arguments, request_id, function=function:
                                   function(**arguments, request_id=request_id))
        return callbacks
