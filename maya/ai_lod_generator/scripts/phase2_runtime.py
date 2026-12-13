# -*- coding: utf-8 -*-
"""Runtime safety guards for Semantic QEM Phase 2."""
from __future__ import annotations

import heapq
from typing import Any, Dict

from .reducers import qem_core

SEMANTIC_REQUIRED_MODES = (
    "semantic_qem",
    "semantic_quad_poly_reduce",
    "semantic_edge_loop_quad",
    "compare_all",
    "quality_retriangulation",
)


def _install_qem_safety() -> None:
    cls = qem_core.ProgressiveQEM
    if getattr(cls, "_safe_edge_rejection_installed", False):
        return

    original_init = cls.__init__
    original_push = cls._push
    original_collapse = cls._collapse

    def init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        self._blocked_edges = set()

    def push(self, a: int, b: int) -> None:
        pair = qem_core._edge(a, b)
        if pair in getattr(self, "_blocked_edges", set()):
            return
        original_push(self, a, b)

    def pop_valid(self):
        checked=0
        while self.heap:
            if checked % 128 == 0: self._check_cancel()
            checked+=1
            _, _, a, b, version_a, version_b, terms, _ = heapq.heappop(self.heap)
            pair = qem_core._edge(a, b)
            if (
                pair in getattr(self, "_blocked_edges", set())
                or not self.active[a]
                or not self.active[b]
                or pair not in self.edge_faces
                or version_a != self.versions[a]
                or version_b != self.versions[b]
            ):
                continue
            total, current_terms, position = self._cost(a, b)
            if abs(total - terms["total"]) > 1.0e-9:
                self._push(a, b)
                continue
            if not self._link_condition(a, b) or self._would_flip(a, b, position):
                self._blocked_edges.add(pair)
                continue
            return a, b, current_terms, position
        return None

    def collapse(self, a: int, b: int, terms, position) -> None:
        blocked = getattr(self, "_blocked_edges", set())
        self._blocked_edges = {
            pair for pair in blocked if a not in pair and b not in pair
        }
        original_collapse(self, a, b, terms, position)

    cls.__init__ = init
    cls._push = push
    cls._pop_valid = pop_valid
    cls._collapse = collapse
    cls._safe_edge_rejection_installed = True


def install(qt_ui: Any) -> None:
    """Install QEM safety and require a Phase 1 map for Semantic modes."""
    _install_qem_safety()
    if getattr(qt_ui.candidate_generator, "_phase2_runtime_guard_installed", False):
        return
    previous_generate = qt_ui.candidate_generator.generate_lods

    def guarded_generate(
        settings: Dict[str, Any],
        selection=None,
        progress=None,
        tool_version: str = "0.7.0",
    ):
        mode = str(settings.get("reducer_mode", "maya_poly_reduce"))
        if mode in SEMANTIC_REQUIRED_MODES and not settings.get("semantic_reports"):
            raise ValueError(
                "Semantic削減モードを使う前に、Semanticタブで重要度マップを生成してください。"
            )
        return previous_generate(
            settings,
            selection=selection,
            progress=progress,
            tool_version=tool_version,
        )

    qt_ui.candidate_generator.generate_lods = guarded_generate
    qt_ui.candidate_generator._phase2_runtime_guard_installed = True
