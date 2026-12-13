"""Maya D&D entrypoint: always load the core bundled with this distribution."""
from pathlib import Path
import sys


def onMayaDroppedPythonFile(*_):
    for parent in Path(__file__).resolve().parents:
        if (parent / "_installer_core" / "__init__.py").is_file():
            sys.path.insert(0, str(parent))
            break
    else:
        raise RuntimeError("_installer_core がありません。ZIPをすべて展開してください。")
    # Maya may already have imported an older installed core during startup.
    for name in list(sys.modules):
        if name == "_installer_core" or name.startswith("_installer_core."):
            del sys.modules[name]
    import importlib
    importlib.invalidate_caches()
    from _installer_core.uninstaller import launch_uninstaller as launch
    launch(__file__)
