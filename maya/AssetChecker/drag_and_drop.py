"""Asset Checker D&D entrypoint. Shared implementation is in maya/_installer_core."""
from pathlib import Path
import sys

for _parent in Path(__file__).resolve().parents:
    if (_parent / "_installer_core" / "__init__.py").is_file():
        sys.path.insert(0, str(_parent))
        break

from _installer_core import launch_installer


def onMayaDroppedPythonFile(*_):
    launch_installer(__file__)
