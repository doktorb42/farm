"""Cheap, dependency-free runtime metrics for the PEva panel process.

CPU uses time.process_time() deltas (all threads of this process, incl. the
WGC callback thread). RAM uses Win32 GetProcessMemoryInfo via ctypes on
Windows, /proc on Linux. No psutil, no extra packages.
"""
from __future__ import annotations

import collections
import ctypes
import os
import time
from dataclasses import dataclass


class RateMeter:
    """Events per second over a sliding window."""
    def __init__(self, window: float = 5.0) -> None:
        self.window = window
        self.events: collections.deque[float] = collections.deque()

    def tick(self, now: float) -> None:
        self.events.append(now)
        self._trim(now)

    def rate(self, now: float) -> float:
        self._trim(now)
        if len(self.events) < 2:
            return 0.0
        span = self.events[-1] - self.events[0]
        if span <= 0:
            return 0.0
        return (len(self.events) - 1) / span

    def _trim(self, now: float) -> None:
        while self.events and now - self.events[0] > self.window:
            self.events.popleft()


class LatencyStats:
    """Last / mean / p95 of recent durations (milliseconds)."""
    def __init__(self, size: int = 120) -> None:
        self.values: collections.deque[float] = collections.deque(maxlen=size)
        self.count = 0

    def add(self, ms: float) -> None:
        self.values.append(float(ms))
        self.count += 1

    @property
    def last(self) -> float | None:
        return self.values[-1] if self.values else None

    @property
    def mean(self) -> float | None:
        return sum(self.values) / len(self.values) if self.values else None

    @property
    def p95(self) -> float | None:
        if not self.values:
            return None
        ordered = sorted(self.values)
        return ordered[min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))]

    def text(self) -> str:
        if not self.values:
            return "—"
        return f"{self.last:.0f}/{self.mean:.0f}/{self.p95:.0f} ms"


def _rss_bytes() -> int | None:
    if os.name == "nt":
        try:
            from ctypes import wintypes

            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t),
                            ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t),
                            ("PeakPagefileUsage", ctypes.c_size_t)]
            pmc = PMC()
            pmc.cb = ctypes.sizeof(PMC)
            k32 = ctypes.WinDLL("kernel32")
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            k32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
            if k32.K32GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
                return int(pmc.WorkingSetSize)
        except (OSError, AttributeError):
            return None
        return None
    try:
        with open("/proc/self/statm", encoding="ascii") as f:
            pages = int(f.read().split()[1])
        return pages * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError):
        return None


@dataclass(frozen=True)
class ProcessUsage:
    cpu_percent_one_core: float | None   # 100 = one full core
    cpu_percent_total: float | None      # share of all logical CPUs
    rss_mb: float | None


class ProcessMonitor:
    def __init__(self) -> None:
        self._wall = time.monotonic()
        self._cpu = time.process_time()
        self._last = ProcessUsage(None, None, None)
        self.cores = os.cpu_count() or 1

    def sample(self, min_interval: float = 1.0) -> ProcessUsage:
        wall = time.monotonic()
        if wall - self._wall < min_interval:
            return self._last
        cpu = time.process_time()
        one = 100.0 * (cpu - self._cpu) / max(wall - self._wall, 1e-6)
        rss = _rss_bytes()
        self._wall, self._cpu = wall, cpu
        self._last = ProcessUsage(round(one, 1), round(one / self.cores, 1),
                                  round(rss / 2**20, 1) if rss else None)
        return self._last
