"""Maya 2026 Standalone: disabled execution leaves a disposable fixture unchanged.

No GUI is opened; no generated code is executed. This is NOT a backend acceptance test.
Invoke with a dedicated MAYA_APP_DIR from dev/isolation/probe_maya_gate.py.
"""
import hashlib
import json
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / 'scripts'), str(root / 'tests')]
import maya.standalone
maya.standalone.initialize(name='python')
try:
    import maya.cmds as cmds
    from custom_validation.scene_query import MayaSceneQuery
    from python_validation.engine import collect, test_package, execute
    from python_validation.contracts import ContractError
    from python_validation.runtime import in_scene
    from test_python_validator import example
    spec, package, _ = example()
    cmds.polyPlane(name='item_LOD0', subdivisionsX=10, subdivisionsY=10, constructionHistory=False)
    cmds.polyPlane(name='item_LOD1', subdivisionsX=8, subdivisionsY=8, constructionHistory=False)
    cmds.select('item_LOD1')
    query = MayaSceneQuery()
    before = collect(query, spec)
    state = lambda: (cmds.ls(long=True), cmds.ls(selection=True, long=True), cmds.currentTime(query=True))
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'fixture.ma'
        cmds.file(rename=str(path)); cmds.file(save=True, type='mayaAscii', force=True)
        # Maya rewrites the save UUID on every save. Exclude only that metadata and timestamp.
        def scene_hash():
            lines = path.read_bytes().splitlines()
            return hashlib.sha256(b'\n'.join(line for line in lines if not line.startswith((b'//Last modified:', b'fileInfo "UUID" ')))).hexdigest()
        before_hash = scene_hash()
        before_text = path.read_text()
        before_state = state()
        before = collect(query, spec)
        attempts = [lambda: test_package('', spec, package, before),
                    lambda: execute('', package['code'], [before], spec),
                    lambda: in_scene(lambda: cmds.createNode('transform', name='MUST_NOT_EXIST'))]
        for attempt in attempts:
            try: attempt()
            except ContractError as error: assert 'Windows専用' in str(error) or '直接実行' in str(error)
            else: raise AssertionError('untrusted execution was allowed')
        assert not cmds.objExists('MUST_NOT_EXIST')
        assert not cmds.file(query=True, modified=True)
        assert state() == before_state
        assert collect(query, spec) == before
        cmds.file(save=True, type='mayaAscii', force=True)
        if scene_hash() != before_hash:
            import difflib
            print(''.join(difflib.unified_diff(before_text.splitlines(True), path.read_text().splitlines(True)))[:4000], flush=True)
            raise AssertionError('fixture serialization changed')
        print('ASSETCHECKER_GATE_RESULT=' + json.dumps({'status': 'PASS', 'kind': 'Maya Standalone fail-closed fixture only',
                          'maya_version': cmds.about(version=True), 'blocked_entries': 3,
                          'snapshot_unchanged': True, 'scene_payload_serialization_unchanged': True,
                          'excluded_save_metadata': ['Last modified', 'fileInfo UUID'],
                          'gui_tested': False, 'untrusted_code_executed': False}), flush=True)
finally:
    maya.standalone.uninitialize()
