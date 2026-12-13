"""Parent owns temporary Maya preferences, including log cleanup after Maya exits."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser()
parser.add_argument("--mayapy", default="C:/Program Files/Autodesk/Maya2026/bin/mayapy.exe")
parser.add_argument("--image", default="")
parser.add_argument("--python", default="", help="External Windows CPython python.exe, not mayapy")
args = parser.parse_args()
with tempfile.TemporaryDirectory(prefix="assetchecker-maya-preferences-") as directory:
    env = dict(os.environ, ASSETCHECKER_TEST_MAYA_APP_DIR=directory, MAYA_APP_DIR=directory,
               MAYA_SKIP_USERSETUP_PY="1", ASSETCHECKER_SMOKE_IMAGE=args.image, ASSETCHECKER_WORKER_PYTHON=args.python)
    try:
        completed = subprocess.run([args.mayapy, "-u", str(Path(__file__).with_name("smoke_python_validator_maya.py"))],
                                   env=env, timeout=120, capture_output=True,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as error:
        print((error.stdout or b"").decode("utf-8", errors="replace"), end="", flush=True)
        print((error.stderr or b"").decode("utf-8", errors="replace"), end="", flush=True)
        raise
stdout = completed.stdout.decode("utf-8", errors="replace")
stderr = completed.stderr.decode("utf-8", errors="replace")
print(stdout, end="")
print(stderr, end="")
passed = completed.returncode == 0 and sum(line.startswith("PYTHON_VALIDATOR_SMOKE:") for line in stdout.splitlines()) == 1
raise SystemExit(0 if passed else 1)
