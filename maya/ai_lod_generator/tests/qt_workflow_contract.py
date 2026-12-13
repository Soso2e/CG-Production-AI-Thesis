"""Actual Qt interactions with an isolated fake Maya adapter, run in a subprocess."""
import os
import sys
from copy import deepcopy
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ['SONATOOLS_FEEDBACK_TEST_MODE']='1'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
maya=ModuleType('maya');cmds=ModuleType('maya.cmds');omui=ModuleType('maya.OpenMayaUI')
maya.cmds=cmds;maya.OpenMayaUI=omui
sys.modules.update({'maya':maya,'maya.cmds':cmds,'maya.OpenMayaUI':omui})
options={}
def option_var(**kw):
    if 'exists' in kw: return kw['exists'] in options
    if 'query' in kw: return options.get(kw['query'])
    if 'remove' in kw: options.pop(kw['remove'],None);return
    for key in ('intValue','stringValue'):
        if key in kw: options[kw[key][0]]=kw[key][1]
cmds.optionVar=option_var;cmds.scriptJob=lambda **kw: None
cmds.objExists=lambda node: True
cmds.ls=lambda *a,**kw: []
cmds.select=lambda *a,**kw: None
cmds.undoInfo=lambda **kw: None
omui.MQtUtil=SimpleNamespace(mainWindow=lambda: None)

from PySide6 import QtWidgets
from scripts import main, source_observation, scene_analyzer
from scripts.semantic import workflow as semantic_workflow
from scripts import production_workflow
from scripts import phase3_runner

app=QtWidgets.QApplication([])
stamp={'source':'original','candidate':'created'}
def observe(source):
    return {'source':source,'stamp':stamp['source' if source=='|mesh' else 'candidate'],
            'stats':{'triangles':100,'vertices':60,'shape_count':1,'uv_coordinates':80,'material_count':1}}
def semantic_map(**kw):
    return {'source':'|mesh','source_stats':{'short_name':'mesh'},'regions':[],
            'planning':{'mode':'preset'},'semantic_map':{'unresolved_region_ids':[],'channel_summaries':{}}}
writes=[]
def generate(settings,selection,**kwargs):
    levels=settings.get('lod_levels',(1,2,3));writes.append(tuple(levels))
    return {'meshes':[{'source':'|mesh','source_stats':{},'output_group':'group','lods':[
        {'level':i,'selected_node':'candidate%d_%d'%(len(writes),i),'selected_metrics':{
            'candidate_triangles':100*settings['remaining_ratios'][i], 'target_error':0,'score':90,
            'numeric_status':'measured','numeric':{'quality_score':90}},'selected_candidate':'semantic_qem'}
        for i in levels]}]}
errors=[]
with patch.object(scene_analyzer,'resolve_mesh_transforms',return_value=['|mesh']), \
     patch.object(scene_analyzer,'mesh_shapes',return_value=['shape']), \
     patch.object(source_observation,'observe',side_effect=observe), \
     patch.object(semantic_workflow,'generate_semantic_map',side_effect=semantic_map), \
     patch.object(production_workflow.facade,'generate_lods',side_effect=generate), \
     patch.object(QtWidgets.QMessageBox,'critical',side_effect=lambda p,t,s: errors.append(s)):
    window=main.run();window.show();app.processEvents()
    assert window.workflow_steps.count()==3
    assert window.tabs.count()==6 and not window.workflow_advanced.isChecked()
    assert not window.workflow_generate_button.isEnabled()
    window.generate_lods();assert not writes
    with patch.object(phase3_runner,'run_experiments') as research:
        window.run_phase3_experiment();research.assert_not_called()
    errors.clear()
    window.workflow_steps.setCurrentIndex(1)
    window.workflow_capture_check.setChecked(False)
    window.workflow_triangle_spins[1].setValue(60)
    assert window.lod_spins[1].value()==60
    window.workflow_recommend_button.click()
    assert window.workflow_mode_standard_button.isChecked()
    assert not window.workflow_ai_card.isVisible()
    window.workflow_approve_button.click()
    assert window.workflow_state.approved and window.workflow_generate_button.isEnabled()
    window.workflow_steps.setCurrentIndex(0);app.processEvents()
    window.workflow_mode_ai_button.click();app.processEvents()
    assert window.workflow_mode_ai_button.isChecked() and window.workflow_ai_card.isVisible()
    window.provider_combo.setCurrentIndex(window.provider_combo.findData('deepseek'))
    assert window.api_key_edit.isEnabled() and window.api_key_visibility.isEnabled()
    assert not window.workflow_state.approved and '警告' in window.workflow_steps.tabText(1)
    assert not window.workflow_generate_button.isEnabled()
    window.api_key_edit.setText('sk-test-session-key');app.processEvents()
    assert not any('DeepSeek API Key' in b for b in window.workflow_state.blockers)
    if window.workflow_ai_connection is not None:
        # Test shared preset + 4-digit PIN vault save, lock, and unlock roundtrip.
        import tempfile
        from _tool_common import ai_connection_vault
        from _tool_common.ai_connection_vault import PinVault
        fake_keychain = {}
        def fake_kc_set(account, secret):
            fake_keychain[account] = secret
        def fake_kc_get(account):
            if account not in fake_keychain:
                raise OSError('missing')
            return fake_keychain[account]
        def fake_kc_delete(account):
            fake_keychain.pop(account, None)
        tmp_vault_dir = tempfile.mkdtemp(prefix='ai_lod_pin_vault_')
        with patch.object(ai_connection_vault, '_macos_keychain_set', side_effect=fake_kc_set), \
             patch.object(ai_connection_vault, '_macos_keychain_get', side_effect=fake_kc_get), \
             patch.object(ai_connection_vault, '_macos_keychain_delete', side_effect=fake_kc_delete):
            window.workflow_ai_connection.vault = PinVault(Path(tmp_vault_dir) / 'vault.json')
            window.workflow_ai_connection.refresh_vault_state()
            idx_ds = window.workflow_ai_connection.preset_combo.findData('deepseek')
            window.workflow_ai_connection.preset_combo.setCurrentIndex(idx_ds)
            window.workflow_ai_connection.key_edit.setText('sk-unified-key')
            window.workflow_ai_connection.pin_edit.setText('1234')
            assert window.workflow_ai_connection.save_with_pin()
            window.workflow_ai_connection.lock_session();app.processEvents()
            assert window.api_key_edit.text() == ''
            window.workflow_ai_connection.pin_edit.setText('1234')
            assert window.workflow_ai_connection.unlock_with_pin() is not None
            app.processEvents()
            assert window.api_key_edit.text() == 'sk-unified-key'
            window.workflow_ai_connection.vault.reset()
    window.api_key_edit.clear();app.processEvents()
    window.provider_combo.setCurrentIndex(window.provider_combo.findData('local'))
    window.workflow_mode_standard_button.click();app.processEvents()
    assert not window.workflow_ai_card.isVisible()
    window.workflow_steps.setCurrentIndex(1);app.processEvents()
    window._workflow_recommend();window._workflow_approve()
    assert window.workflow_state.approved
    window.workflow_generate_button.click()
    assert writes==[(1,2,3)] and window.workflow_table.rowCount()==3
    with patch.object(phase3_runner,'run_experiments',return_value={'experiment_id':'mock','scenarios':[]}) as research, \
         patch.object(QtWidgets.QMessageBox,'question',return_value=QtWidgets.QMessageBox.No) as question, \
         patch.object(QtWidgets.QMessageBox,'information'):
        window.run_phase3_experiment();research.assert_not_called()
        question.return_value=QtWidgets.QMessageBox.Yes
        window.run_phase3_experiment();research.assert_called_once()
    assert window.workflow_results.isVisible() and not window.workflow_preflight.isVisible()
    window.workflow_adopt_button.click();assert len(window.workflow_state.adopted)==1
    first={l['level']:l['selected_node'] for m,l in window._workflow_rows}
    window.workflow_regen_checks[2].setChecked(True);window.workflow_regen_button.click()
    current={l['level']:l['selected_node'] for m,l in window._workflow_rows}
    assert writes[-1]==(2,) and current[1]==first[1] and current[3]==first[3] and current[2]!=first[2]
    window.workflow_edit_button.click();assert window.workflow_preflight.isVisible()
    window.use_vlm_check.setChecked(True)
    assert not window.workflow_state.approved and not window.workflow_generate_button.isEnabled()
    window.use_vlm_check.setChecked(False);window.workflow_reapprove_button.click()
    stamp['source']='same_count_vertex_edit'
    window.generate_lods();assert len(writes)==2 and not window.workflow_state.approved
    assert errors and '古い' in errors[-1]
    errors.clear()
    window.workflow_reapprove_button.click();window.generate_lods()
    stamp['candidate']='edited'
    window.workflow_adopt_button.click()
    assert not window.workflow_state.adopted and '生成LODが変更' in errors[-1]
    window._workflow_busy=True;window.generate_lods();assert len(writes)==3
    window._workflow_busy=False;window.close();app.processEvents()
print('Qt workflow interaction contract passed')
