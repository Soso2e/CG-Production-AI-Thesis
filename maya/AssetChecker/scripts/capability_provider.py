"""Optional host provider; standalone UI does not import Core or MayaAgent."""
from pathlib import Path

DRAFT = 'https://json-schema.org/draft/2020-12/schema'

def definitions():
    return [{
        'name': 'asset.validate', 'version': '1.0.0',
        'description': '既存Validatorで検査。Selection未対応はunsupported。',
        'risks': ['read_only'], 'confirmation_mode': 'never',
        'input_schema': {'$schema': DRAFT, 'type': 'object', 'additionalProperties': False,
            'properties': {'scope': {'enum': ['scene', 'selection']},
                'targets': {'type': 'array', 'items': {'type': 'string', 'minLength': 1}, 'maxItems': 64},
                'validator_ids': {'type': 'array', 'items': {'type': 'string'}, 'maxItems': 64}},
            'required': ['scope', 'targets'],
            'allOf': [{'if': {'properties': {'scope': {'const': 'selection'}}},
                       'then': {'properties': {'targets': {'minItems': 1}}}}]},
        'output_schema': {'$schema': DRAFT, 'type': 'object', 'additionalProperties': False,
            'required': ['findings', 'results', 'unchecked', 'request_id'],
            'properties': {'findings': {'type': 'array', 'items': {'type': 'object',
                'required': ['target', 'source', 'metric', 'value', 'unit', 'status', 'conditions', 'request_id']}},
                'results': {'type': 'array', 'items': {'type': 'object',
                    'required': ['validator_id', 'status', 'scope', 'targets', 'details'],
                    'properties': {'status': {'enum': ['SUCCESS', 'WARNING', 'FAIL', 'ERROR', 'unsupported', 'skipped', 'unchecked']}}}},
                'unchecked': {'type': 'array', 'items': {'type': 'string'}}, 'request_id': {'type': 'string'}}},
        'metadata': {'capability': {'contract_version': 1, 'selection': 'explicit_targets',
            'preconditions': ['Maya main thread; targets exist'], 'verify': True,
            'supports_undo': False, 'execution': 'sync'}},
    }]


def initialize():
    # Installed AssetChecker historically uses top-level framework/custom_validation.
    import sys
    scripts = str(Path(__file__).parent)
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    from framework.facade import validate_scene
    from custom_validation.scene_query import MayaSceneQuery
    from framework.loader import load_engine_validators
    import maya.cmds  # Engine availability, no UI creation or scene writes.
    load_engine_validators()
    return {'asset.validate': lambda arguments, request_id: validate_scene(**arguments, request_id=request_id)}
