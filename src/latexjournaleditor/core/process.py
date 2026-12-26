"""Running external programs so that they can always be stopped.

On Windows every program runs in a Job Object. Closing the job kills the whole
process tree, and the job carries memory and process-count limits.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path


class CancelToken:
    def __init__(self) -> None:
        self._e = threading.Event()

    def cancel(self) -> None:
        self._e.set()

    @property
    def cancelled(self) -> bool:
        return self._e.is_set()


@dataclass
class Result:
    args: list[str]
    code: int
    output: str
    seconds: float
    timed_out: bool = False
    cancelled: bool = False
    extra: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.code == 0 and not self.timed_out and not self.cancelled


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _BASIC(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _IO(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rb", "wb", "ob")]

    class _EXT(ctypes.Structure):
        _fields_ = [
            ("Basic", _BASIC),
            ("Io", _IO),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    _k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]

    class _Job:
        def __init__(self, memory_mb: int, max_processes: int):
            self.h = _k32.CreateJobObjectW(None, None)
            info = _EXT()
            flags = 0x2000  # KILL_ON_JOB_CLOSE
            if max_processes:
                flags |= 0x8
                info.Basic.ActiveProcessLimit = max_processes
            if memory_mb:
                flags |= 0x200
                info.JobMemoryLimit = memory_mb << 20
            info.Basic.LimitFlags = flags
            _k32.SetInformationJobObject(self.h, 9, ctypes.byref(info), ctypes.sizeof(info))

        def add(self, p: subprocess.Popen) -> None:
            _k32.AssignProcessToJobObject(self.h, int(p._handle))

        def kill(self) -> None:
            if self.h:
                _k32.TerminateJobObject(self.h, 1)

        def close(self) -> None:
            if self.h:
                _k32.CloseHandle(self.h)
                self.h = None

    _FLAGS = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
else:

    class _Job:  # process group instead of a job
        def __init__(self, memory_mb: int, max_processes: int):
            self.p = None

        def add(self, p):
            self.p = p

        def kill(self):
            import signal

            if self.p:
                try:
                    os.killpg(self.p.pid, signal.SIGKILL)
                except OSError:
                    pass

        def close(self):
            pass

    _FLAGS = 0


def run(
    args: list[str | Path],
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    timeout: float | None = None,
    token: CancelToken | None = None,
    on_line: Callable[[str], None] | None = None,
    memory_mb: int = 0,
    max_processes: int = 0,
    stdin: bytes | None = None,
    encoding: str = "utf-8",
) -> Result:
    """Run a program, streaming its output. Never raises for a non-zero exit."""
    argv = [str(a) for a in args]
    t0 = time.monotonic()
    job = _Job(memory_mb, max_processes)
    try:
        p = subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=_FLAGS,
            start_new_session=sys.platform != "win32",
        )
    except OSError as e:
        job.close()
        return Result(argv, 127, f"cannot start {argv[0]}: {e}", 0.0)
    job.add(p)
    lines: list[str] = []

    def reader() -> None:
        for raw in p.stdout:
            s = raw.decode(encoding, "replace").rstrip("\r\n")
            lines.append(s)
            if on_line:
                on_line(s)

    th = threading.Thread(target=reader, daemon=True)
    th.start()
    if stdin is not None:
        try:
            p.stdin.write(stdin)
            p.stdin.close()
        except OSError:
            pass
    timed_out = cancelled = False
    while True:
        try:
            p.wait(0.05)
            break
        except subprocess.TimeoutExpired:
            if token and token.cancelled:
                cancelled = True
            elif timeout and time.monotonic() - t0 > timeout:
                timed_out = True
            else:
                continue
            job.kill()
            p.wait(10)
            break
    th.join(2)
    job.close()
    return Result(argv, p.returncode, "\n".join(lines), time.monotonic() - t0, timed_out, cancelled)
