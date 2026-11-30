"""Run a long function (usually local-AI work) in a background thread, safely.

Rules learned the hard way: signals from the worker are connected only to bound methods of a QObject that lives in
the GUI thread (JobRunner itself), and a running thread is never destroyed — if its owner goes away it is parked in
_KEEP_ALIVE until it has finished.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QThread, Signal

from meinkorpus.core.db import Database

_KEEP_ALIVE: list = []


class _Job(QObject):
    progress = Signal(str)
    done = Signal(object)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, db_path, fn):
        super().__init__()
        self.db_path, self.fn = db_path, fn

    def run(self):
        db = None
        try:
            db = Database(self.db_path)
            res = self.fn(db, self.progress.emit, lambda: QThread.currentThread().isInterruptionRequested())
            self.done.emit(res)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")
        finally:
            if db is not None:
                try:
                    db.close()
                except Exception:  # noqa: BLE001
                    pass
            self.finished.emit()


class JobRunner(QObject):
    """One job at a time. Callbacks are plain callables; they are always invoked in the GUI thread."""
    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self._thread: QThread | None = None
        self._job: _Job | None = None
        self._cb = (None, None, None, None)

    def busy(self) -> bool:
        return self._thread is not None and self._thread.isRunning()

    def start(self, fn, on_done=None, on_progress=None, on_failed=None, on_finished=None) -> bool:
        """fn(db, report(str), cancelled() -> bool) -> result. Returns False if a job is already running."""
        if self.busy():
            return False
        self._cb = (on_done, on_progress, on_failed, on_finished)
        self._thread = QThread()
        self._job = _Job(self.db.path, fn)
        self._job.moveToThread(self._thread)
        self._thread.started.connect(self._job.run)
        self._job.progress.connect(self._on_progress)
        self._job.done.connect(self._on_done)
        self._job.failed.connect(self._on_failed)
        self._job.finished.connect(self._on_finished)
        pair = (self._thread, self._job)
        _KEEP_ALIVE.append(pair)
        self._thread.finished.connect(lambda p=pair: _KEEP_ALIVE.remove(p) if p in _KEEP_ALIVE else None)
        self._thread.start()
        return True

    def cancel(self) -> None:
        if self.busy():
            self._thread.requestInterruption()

    def abandon(self) -> None:
        """The owner is closing: stop listening; the thread finishes on its own."""
        self.cancel()
        self._cb = (None, None, None, None)

    # slots (GUI thread)
    def _on_progress(self, msg: str):
        if self._cb[1]:
            self._cb[1](msg)

    def _on_done(self, res):
        if self._cb[0]:
            self._cb[0](res)

    def _on_failed(self, msg: str):
        if self._cb[2]:
            self._cb[2](msg)

    def _on_finished(self):
        th = self._thread
        if th is not None:
            th.quit()
        cb = self._cb[3]
        if cb:
            cb()


def ai_client(db: Database, parent=None):
    """(client, cfg) for the local model, or (None, cfg) after telling the user how to enable it."""
    from meinkorpus.ai.config import AIConfig
    cfg = AIConfig.load(db)
    if not cfg.enabled:
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.information(parent, "✨ AI", "This tool uses the local AI model. Enable it first: AI tab → ⚙ → Enable AI features.")
        return None, cfg
    from meinkorpus.ui.ai_panel import make_client
    return make_client(cfg), cfg
