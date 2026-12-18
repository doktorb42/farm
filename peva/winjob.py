"""Child processes that die together with PEva.

A llama-server started by PEva keeps ~5 GB of VRAM. If the panel is closed
the wrong way (console closed, Ctrl+C, crash, the benchmark stopped from the
panel) a plain child process survives and the memory stays taken. A Windows
Job Object with KILL_ON_JOB_CLOSE ends the child the moment our process ends,
however it ends.

Also: `stale_servers()` / `kill_stale()` find llama-server processes left over
from earlier runs on OUR port (same exe, "--port N" in its command line) so a
new start does not stack a second model on the graphics card.
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
from ctypes import wintypes

_JOB = None
JobObjectExtendedLimitInformation = 9
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
PROCESS_SET_QUOTA, PROCESS_TERMINATE = 0x0100, 0x0001


class _IO(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in
                ("r", "w", "o", "rb", "wb", "ob")]


class _BASIC(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD)]


class _EXT(ctypes.Structure):
    _fields_ = [("Basic", _BASIC), ("Io", _IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t)]


def _job():
    global _JOB
    if _JOB is None:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = wintypes.HANDLE
        h = k.CreateJobObjectW(None, None)
        if not h:
            return None
        info = _EXT()
        info.Basic.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        if not k.SetInformationJobObject(h, JobObjectExtendedLimitInformation, ctypes.byref(info),
                                         ctypes.sizeof(info)):
            return None
        _JOB = h          # kept open for the life of this process on purpose
    return _JOB


def bind_to_us(proc: subprocess.Popen) -> bool:
    """End `proc` automatically when this Python process ends. Windows only."""
    if os.name != "nt":
        return False
    job = _job()
    if job is None:
        return False
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    h = k.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, proc.pid)
    if not h:
        return False
    try:
        return bool(k.AssignProcessToJobObject(job, h))
    finally:
        k.CloseHandle(h)


def matches(cmdline: str, exe_path: str, port: int, exe: str) -> bool:
    a = os.path.normcase(os.path.abspath(exe_path or ""))
    b = os.path.normcase(os.path.abspath(exe))
    parts = (cmdline or "").split()
    return a == b and any(p == "--port" and i + 1 < len(parts) and parts[i + 1].strip('"') == str(port)
                          for i, p in enumerate(parts))


def stale_servers(exe: str, port: int) -> list[int]:
    """PIDs of `exe` processes started with --port `port` (left from earlier runs)."""
    if os.name != "nt":
        return []
    name = os.path.basename(exe).replace("'", "")
    ps = ("Get-CimInstance Win32_Process -Filter \"Name='" + name + "'\" | "
          "Select-Object ProcessId,ExecutablePath,CommandLine | ConvertTo-Json -Compress")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                             capture_output=True, text=True, timeout=20,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
        rows = json.loads(out) if out else []
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    if isinstance(rows, dict):
        rows = [rows]
    return [int(r["ProcessId"]) for r in rows
            if matches(r.get("CommandLine") or "", r.get("ExecutablePath") or "", port, exe)
            and int(r["ProcessId"]) != os.getpid()]


def kill_stale(exe: str, port: int) -> int:
    n = 0
    for pid in stale_servers(exe, port):
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, timeout=10,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            n += 1
        except (OSError, subprocess.SubprocessError):
            pass
    return n
