"""Make PEva's own process DPI aware BEFORE any window/Tk is created.

Without this, on a scaled display (125%/150%) GetClientRect returns
virtualised (smaller) coordinates while WGC returns physical pixels, and the
client-area crop would be wrong. Only affects the PEva panel process.
"""
from __future__ import annotations

import ctypes
import os


def enable_dpi_awareness() -> str:
    if os.name != "nt":
        return "n/a"
    try:
        # PER_MONITOR_AWARE_V2 = -4 (Windows 10 1703+)
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return "per-monitor-v2"
    except (AttributeError, OSError):
        pass
    try:
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:   # PER_MONITOR
            return "per-monitor"
    except (AttributeError, OSError):
        pass
    try:
        if ctypes.windll.user32.SetProcessDPIAware():
            return "system"
    except (AttributeError, OSError):
        pass
    return "unaware"
