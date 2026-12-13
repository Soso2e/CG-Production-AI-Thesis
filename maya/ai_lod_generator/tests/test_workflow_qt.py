import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class WorkflowQtTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec('PySide6'), 'PySide6 is checked by CI and mayapy smoke')
    def test_three_step_interactions_and_write_gates(self):
        # Feedback telemetry and run reports resolve the real user folders from
        # HOME; a test must never write (or queue uploads) there.
        home=tempfile.mkdtemp(prefix='ai_lod_qt_home_')
        maya_dir=str(Path(__file__).resolve().parents[2])
        path=os.pathsep.join(p for p in (maya_dir,os.environ.get('PYTHONPATH','')) if p)
        result=subprocess.run([sys.executable,str(Path(__file__).with_name('qt_workflow_contract.py'))],
             env=dict(os.environ,QT_QPA_PLATFORM='offscreen',HOME=home,USERPROFILE=home,PYTHONPATH=path,
                      AI_LOD_REPORT_DIR=os.path.join(home,'ai_lod')),
             capture_output=True,text=True,encoding='utf-8',timeout=120)
        self.assertEqual(result.returncode,0,result.stderr[-4000:])
        self.assertIn('contract passed',result.stdout)
