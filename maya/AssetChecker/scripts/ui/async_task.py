# -*- coding: utf-8 -*-
"""Small QThread helper for HTTP-only background work."""

from __future__ import annotations

import traceback
from collections.abc import Callable

from ui.qt_compat import QtCore


class _Worker(QtCore.QObject):
    succeeded = QtCore.Signal(object)
    failed = QtCore.Signal(str)
    finished = QtCore.Signal()

    def __init__(self, function: Callable[[], object]) -> None:
        super().__init__()
        self.function = function

    @QtCore.Slot()
    def run(self) -> None:
        try:
            self.succeeded.emit(self.function())
        except Exception as error:
            traceback.print_exc()
            self.failed.emit(f"{type(error).__name__}: {error}")
        finally:
            self.finished.emit()


class AsyncTaskController(QtCore.QObject):
    """Own HTTP worker threads and relay all callbacks onto the Maya UI thread."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._tasks: dict[_Worker, tuple] = {}
        self._generation = 0

    def start(
        self,
        function: Callable[[], object],
        *,
        on_success: Callable[[object], None],
        on_error: Callable[[str], None],
        on_finished: Callable[[], None] | None = None,
    ) -> None:
        self._generation += 1
        generation = self._generation
        thread = QtCore.QThread(self)
        worker = _Worker(function)
        worker.moveToThread(thread)
        self._tasks[worker] = (
            thread,
            generation,
            on_success,
            on_error,
            on_finished,
        )

        worker.succeeded.connect(self._on_succeeded)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(self._on_worker_finished)
        worker.finished.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(lambda worker=worker: self._cleanup(worker))
        thread.started.connect(worker.run)
        thread.start()

    @QtCore.Slot(object)
    def _on_succeeded(self, value: object) -> None:
        worker = self.sender()
        task = self._tasks.get(worker)
        if task is None:
            return
        _, generation, on_success, _, _ = task
        if generation == self._generation:
            on_success(value)

    @QtCore.Slot(str)
    def _on_failed(self, message: str) -> None:
        worker = self.sender()
        task = self._tasks.get(worker)
        if task is None:
            return
        _, generation, _, on_error, _ = task
        if generation == self._generation:
            on_error(message)

    @QtCore.Slot()
    def _on_worker_finished(self) -> None:
        worker = self.sender()
        task = self._tasks.get(worker)
        if task is None:
            return
        _, generation, _, _, on_finished = task
        if on_finished is not None and generation == self._generation:
            on_finished()

    def _cleanup(self, worker: _Worker) -> None:
        task = self._tasks.pop(worker, None)
        if task is not None:
            task[0].deleteLater()

    def cancel_all(self) -> None:
        self._generation += 1
        for thread, *_ in tuple(self._tasks.values()):
            thread.requestInterruption()
