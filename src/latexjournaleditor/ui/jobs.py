"""Work in background threads with the result delivered to the UI thread."""

from __future__ import annotations

import traceback
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from ..core.process import CancelToken


class Job(QObject):
    done = Signal(object)
    failed = Signal(str, str)  # message, details
    cancelled = Signal()
    progress = Signal(str, float)
    text = Signal(str)
    ended = Signal()

    def __init__(self, title: str = ""):
        super().__init__()
        self.title, self.token = title, CancelToken()
        self.running = True

    def cancel(self) -> None:
        self.token.cancel()


_live: set[Job] = set()
_pool = QThreadPool()
_pool.setMaxThreadCount(6)


class _Run(QRunnable):
    def __init__(self, job: Job, fn: Callable[[Job], Any]):
        super().__init__()
        self.job, self.fn = job, fn

    def run(self) -> None:
        j = self.job
        try:
            r = self.fn(j)
            j.cancelled.emit() if isinstance(r, InterruptedError) else j.done.emit(r)
        except InterruptedError:
            j.cancelled.emit()
        except Exception as e:
            j.failed.emit(str(e) or type(e).__name__, traceback.format_exc())
        finally:
            j.running = False
            j.ended.emit()


def start(fn: Callable[[Job], Any], done: Callable[[Any], None] | None = None, failed: Callable[[str, str], None] | None = None, title: str = "", job: Job | None = None) -> Job:
    """Run ``fn(job)`` in a thread. ``job.progress`` and ``job.text`` can be emitted from it."""
    j = job or Job(title)
    _live.add(j)
    if done:
        j.done.connect(done)
    if failed:
        j.failed.connect(failed)
    j.ended.connect(lambda: _live.discard(j))
    _pool.start(_Run(j, fn))
    return j


def stop_all(ms: int = 5000) -> bool:
    for j in list(_live):
        j.cancel()
    return _pool.waitForDone(ms)


def active() -> list[Job]:
    return [j for j in _live if j.running]
