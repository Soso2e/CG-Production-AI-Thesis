# -*- coding: utf-8 -*-
"""AI LOD Generator package entry point."""

__version__ = "0.13.0"
__author__ = "Sona"


def run():
    """AI LOD Generatorを起動するエントリーポイント。"""
    from . import main
    return main.run()


__all__ = ["run", "__version__"]
