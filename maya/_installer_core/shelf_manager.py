"""Maya shelf operations. Maya外では安全に何もしない。"""
from __future__ import annotations

from pathlib import Path


def _save_all_shelves(mel) -> None:
    """Flush shelf edits to Maya's version-specific shelf files."""
    try:
        mel.eval("global string $gShelfTopLevel; saveAllShelves $gShelfTopLevel;")
    except Exception as exc:
        from maya import cmds
        cmds.warning("[SonaTools] シェルフ保存に失敗しました。再起動後に確認してください: %s" % exc)


def add(tool_name: str, version: str, modules: Path, source: Path) -> None:
    try:
        from maya import cmds, mel  # type: ignore
    except ImportError:
        return
    shelf, label = "SonaTools", "%s v%s" % (tool_name, version)
    remove(tool_name, modules)
    mel_file = source / "shelves" / "add_to_shelf.mel"
    if not mel_file.exists():
        return
    icon = next(iter((modules / tool_name / "icon").glob("*.png")), Path("pythonFamily.png"))
    command = shelf_command(tool_name, modules)
    # Keep the MEL ABI for legacy callers, but identify our own buttons explicitly.
    if not cmds.shelfLayout(shelf, exists=True):
        parent = mel.eval('$tmp = $gShelfTopLevel')
        cmds.shelfLayout(shelf, parent=parent)
    cmds.shelfButton(parent=shelf, label=label, annotation=label,
                     image1=str(icon), sourceType="python", command=command,
                     docTag="SonaTools/" + tool_name)
    _save_all_shelves(mel)


def shelf_command(tool_name: str, modules: Path) -> str:
    return "import sys,importlib;sys.path.insert(0,%r) if %r not in sys.path else None;m=importlib.import_module(%r);importlib.reload(m);m.run()" % (modules.as_posix(), modules.as_posix(), tool_name)


def _owned(cmds, child: str, tool: str, modules: Path) -> bool:
    if cmds.objectTypeUI(child) != "shelfButton":
        return False
    if cmds.shelfButton(child, q=True, docTag=True) == "SonaTools/" + tool:
        return True
    label = cmds.shelfButton(child, q=True, label=True) or ""
    command = cmds.shelfButton(child, q=True, command=True) or ""
    legacy = "import sys,importlib;sys.path.insert(0,r'%s') if r'%s' not in sys.path else None;m=importlib.import_module('%s');importlib.reload(m);m.run()" % (modules.as_posix(), modules.as_posix(), tool)
    legacy_master = (
        "import sys,importlib;_p=r'%s';" % modules.as_posix()
        + "sys.path.insert(0,_p) if _p not in sys.path else None;"
        + "_m=importlib.import_module('%s');" % tool
        + "importlib.reload(_m);"
        + "(getattr(_m,'run')() if hasattr(_m,'run') else "
        + "__import__('maya.cmds',fromlist=['cmds']).cmds.warning('[Installer] run() not found'));"
    )
    return label.startswith(tool + " v") and command in {legacy, legacy_master}


def remove(tool_name: str, modules: Path | None = None) -> None:
    try:
        from maya import cmds, mel  # type: ignore
    except ImportError:
        return
    if modules is None:
        from .paths import modules_dir
        modules = modules_dir()
    changed = False
    for shelf in cmds.lsUI(type="shelfLayout") or []:
        for child in cmds.shelfLayout(shelf, q=True, childArray=True) or []:
            if _owned(cmds, child, tool_name, modules):
                cmds.deleteUI(child)
                changed = True
    if changed:
        _save_all_shelves(mel)
