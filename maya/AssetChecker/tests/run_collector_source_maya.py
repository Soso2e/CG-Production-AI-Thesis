"""Own temporary Maya preferences until the child process has fully exited."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

parser = argparse.ArgumentParser()
parser.add_argument("--mayapy", default="C:/Program Files/Autodesk/Maya2026/bin/mayapy.exe")
parser.add_argument("--python", default=sys.executable)
args = parser.parse_args()
with tempfile.TemporaryDirectory(prefix="assetchecker-source-acceptance-") as directory:
    env = dict(os.environ, ASSETCHECKER_TEST_MAYA_APP_DIR=directory, MAYA_APP_DIR=directory,
               MAYA_SKIP_USERSETUP_PY="1", QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1",
               ASSETCHECKER_WORKER_PYTHON=args.python)
    completed = subprocess.run([args.mayapy, "-X", "utf8", "-u",
        str(Path(__file__).with_name("smoke_collector_source_maya.py"))],
        env=env, capture_output=True, timeout=160,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
stdout = completed.stdout.decode("utf-8", errors="replace")
stderr = completed.stderr.decode("utf-8", errors="replace")
print(stdout, end="")
print(stderr, end="")
markers = [line for line in stdout.splitlines() if line.startswith("COLLECTOR_SOURCE_SMOKE:")]
passed = completed.returncode == 0 and len(markers) == 1 and json.loads(markers[0].split(":", 1)[1])["ok"] is True
raise SystemExit(0 if passed else 1)
