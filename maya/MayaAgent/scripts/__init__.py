"""Independent read-only MayaAgent product; optional Host dependencies load on run."""
__version__='0.2.0'
def run():
    from pathlib import Path
    import sys
    dependencies = Path(__file__).resolve().parent / '_dependencies'
    if dependencies.is_dir() and str(dependencies) not in sys.path:
        # Maya plug-ins may already have loaded dependencies such as attr.
        # Keep their companion packages ahead of our fallback dependencies.
        sys.path.append(str(dependencies))
    from .main import run as start
    return start()
