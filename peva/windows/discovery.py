"""Locate exactly one target: Survival.exe window in explicitly named Sandboxie box.

No guessing by title, window position, foreground state or PID alone.
"""
from __future__ import annotations

import ctypes
import os
from dataclasses import dataclass
from pathlib import PureWindowsPath
from typing import Callable, Iterable


@dataclass(frozen=True)
class WindowActivity:
    visible: bool
    minimized: bool
    foreground: bool


class WindowNotVerified(RuntimeError):
    pass


class WindowNotFound(WindowNotVerified):
    """No Survival.exe window in the requested box (maps to NO_WINDOW)."""


class WindowAmbiguous(WindowNotVerified):
    """More than one candidate in the requested box (maps to AMBIGUOUS)."""


@dataclass(frozen=True)
class WindowGeometry:
    """Screen rectangles in physical pixels (process must be DPI aware).

    window: DWM extended frame bounds = what WGC captures for a window.
    client: client area (game render surface, without title bar/borders).
    """
    window: tuple[int, int, int, int]
    client: tuple[int, int, int, int]


@dataclass(frozen=True)
class GameWindow:
    hwnd: int
    pid: int
    title: str
    executable_path: str
    # Process creation time (FILETIME as int). Guards against PID reuse after
    # a game restart. None = unknown (then only PID/HWND/path/box are checked).
    process_started: int | None = None


def is_game_exe(path: str) -> bool:
    return PureWindowsPath(path).name.casefold() == "survival.exe"


def choose_target(windows: Iterable[GameWindow], box_name: str,
                  box_for_pid: Callable[[int], str | None]) -> GameWindow:
    """Pure selection layer; deliberately fails closed when ambiguous."""
    matches = []
    for window in windows:
        if window.hwnd <= 0 or window.pid <= 0 or not is_game_exe(window.executable_path):
            continue
        sandbox = box_for_pid(window.pid)
        if sandbox is not None and sandbox.casefold() == box_name.casefold():
            matches.append(window)
    if len(matches) == 0:
        raise WindowNotFound(f"Nie znaleziono okna Survival.exe w piaskownicy '{box_name}'.")
    if len(matches) > 1:
        raise WindowAmbiguous(f"W piaskownicy '{box_name}' wykryto {len(matches)} okien gry: "
                                "odmowa wyboru, aby nie pomylić kont.")
    return matches[0]


class WindowsWindowReader:
    def __init__(self) -> None:
        if os.name != "nt":
            raise RuntimeError("Tylko Windows")
        from ctypes import wintypes
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.u = self.user32
        self.k = self.kernel32
        self.WT = wintypes
        self.u.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
        self.u.EnumWindows.restype = wintypes.BOOL
        self.u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self.u.GetWindowThreadProcessId.restype = wintypes.DWORD
        self.u.IsWindow.argtypes = [wintypes.HWND]
        self.u.IsWindow.restype = wintypes.BOOL
        self.u.IsWindowVisible.argtypes = [wintypes.HWND]
        self.u.IsWindowVisible.restype = wintypes.BOOL
        self.u.IsIconic.argtypes = [wintypes.HWND]
        self.u.IsIconic.restype = wintypes.BOOL
        self.u.IsZoomed.argtypes = [wintypes.HWND]
        self.u.IsZoomed.restype = wintypes.BOOL
        self.u.GetWindowPlacement.argtypes = [wintypes.HWND, ctypes.c_void_p]
        self.u.GetWindowPlacement.restype = wintypes.BOOL
        self.u.SetWindowPlacement.argtypes = [wintypes.HWND, ctypes.c_void_p]
        self.u.SetWindowPlacement.restype = wintypes.BOOL
        self.u.GetForegroundWindow.argtypes = []
        self.u.GetForegroundWindow.restype = wintypes.HWND
        self.u.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        self.u.GetWindowTextLengthW.restype = ctypes.c_int
        self.u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self.u.GetWindowTextW.restype = ctypes.c_int
        self.k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self.k.OpenProcess.restype = wintypes.HANDLE
        self.k.CloseHandle.argtypes = [wintypes.HANDLE]
        self.k.CloseHandle.restype = wintypes.BOOL
        self.k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                                      wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        self.k.QueryFullProcessImageNameW.restype = wintypes.BOOL
        self.k.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        self.k.GetProcessTimes.restype = wintypes.BOOL
        self.u.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        self.u.GetClientRect.restype = wintypes.BOOL
        self.u.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
        self.u.ClientToScreen.restype = wintypes.BOOL
        self.u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        self.u.GetWindowRect.restype = wintypes.BOOL
        try:
            self.dwm = ctypes.WinDLL("dwmapi")
            self.dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD,
                                                       ctypes.c_void_p, wintypes.DWORD]
            self.dwm.DwmGetWindowAttribute.restype = ctypes.c_long
        except OSError:
            self.dwm = None

    def activity_for_hwnd(self, hwnd: int) -> WindowActivity:
        if not self.u.IsWindow(hwnd):
            return WindowActivity(False, False, False)
        return WindowActivity(
            visible=bool(self.u.IsWindowVisible(hwnd)),
            minimized=bool(self.u.IsIconic(hwnd)),
            foreground=(self.u.GetForegroundWindow() == hwnd),
        )

    def path_for_pid(self, pid: int) -> str | None:
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = self.k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None
        try:
            buf = ctypes.create_unicode_buffer(32768)
            size = self.WT.DWORD(len(buf))
            if self.k.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return buf.value
        finally:
            self.k.CloseHandle(handle)
        return None

    def process_started(self, pid: int) -> int | None:
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = self.k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None
        try:
            ft = [self.WT.FILETIME() for _ in range(4)]
            if self.k.GetProcessTimes(handle, *(ctypes.byref(f) for f in ft)):
                return (ft[0].dwHighDateTime << 32) | ft[0].dwLowDateTime
        finally:
            self.k.CloseHandle(handle)
        return None

    def geometry(self, hwnd: int) -> WindowGeometry | None:
        """Window (as captured by WGC) and client rectangles, or None."""
        if not self.u.IsWindow(hwnd):
            return None
        rect = self.WT.RECT()
        ok = False
        if self.dwm is not None:
            DWMWA_EXTENDED_FRAME_BOUNDS = 9
            ok = self.dwm.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS,
                                                ctypes.byref(rect), ctypes.sizeof(rect)) == 0
        if not ok and not self.u.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None
        client = self.WT.RECT()
        origin = self.WT.POINT(0, 0)
        if not self.u.GetClientRect(hwnd, ctypes.byref(client)):
            return None
        if not self.u.ClientToScreen(hwnd, ctypes.byref(origin)):
            return None
        return WindowGeometry(
            (rect.left, rect.top, rect.right, rect.bottom),
            (origin.x, origin.y, origin.x + client.right, origin.y + client.bottom),
        )

    def resize_client(self, hwnd: int, width: int, height: int) -> tuple[bool, str]:
        """Operator-requested: set the CLIENT area of the verified PEva window
        to width x height. No move, no z-order change, no activation, no
        input to the game. The caller must re-verify the binding first."""
        if not (200 <= width <= 8000 and 200 <= height <= 8000):
            return False, "niepoprawny rozmiar"
        if not self.u.IsWindow(hwnd):
            return False, "okno nie istnieje"
        if self.u.IsIconic(hwnd):
            return False, "okno zminimalizowane — najpierw je przywróć"
        if self.u.IsZoomed(hwnd):
            # Maximised: restore WITHOUT activation (SW_SHOWNOACTIVATE) first.
            class WINDOWPLACEMENT(ctypes.Structure):
                _fields_ = [("length", ctypes.c_uint), ("flags", ctypes.c_uint),
                            ("showCmd", ctypes.c_uint), ("ptMinPosition", self.WT.POINT),
                            ("ptMaxPosition", self.WT.POINT), ("rcNormalPosition", self.WT.RECT)]
            wp = WINDOWPLACEMENT()
            wp.length = ctypes.sizeof(wp)
            if not self.u.GetWindowPlacement(hwnd, ctypes.byref(wp)):
                return False, "nie można odczytać położenia okna"
            wp.showCmd = 4      # SW_SHOWNOACTIVATE
            if not self.u.SetWindowPlacement(hwnd, ctypes.byref(wp)):
                return False, "nie można przywrócić zmaksymalizowanego okna"
            if self.u.IsZoomed(hwnd):
                return False, "okno nadal zmaksymalizowane (tryb pełnoekranowy gry?)"
        outer = self.WT.RECT()
        client = self.WT.RECT()
        if not self.u.GetWindowRect(hwnd, ctypes.byref(outer)) or \
                not self.u.GetClientRect(hwnd, ctypes.byref(client)):
            return False, "nie można odczytać rozmiaru okna"
        extra_w = (outer.right - outer.left) - client.right
        extra_h = (outer.bottom - outer.top) - client.bottom
        SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_NOOWNERZORDER = 0x2, 0x4, 0x10, 0x200
        if not hasattr(self, "_swp"):
            self._swp = self.u.SetWindowPos
            self._swp.argtypes = [self.WT.HWND, self.WT.HWND, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, ctypes.c_uint]
            self._swp.restype = self.WT.BOOL
        ok = self._swp(hwnd, None, 0, 0, width + extra_w, height + extra_h,
                       SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOOWNERZORDER)
        if not ok:
            return False, f"SetWindowPos odrzucone (błąd {ctypes.get_last_error()})"
        return True, ""

    def window_pid(self, hwnd: int) -> int | None:
        if not self.u.IsWindow(hwnd):
            return None
        pid = self.WT.DWORD(0)
        self.u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value or None

    def enumerate_windows(self) -> list[GameWindow]:
        windows: list[GameWindow] = []
        CALLBACK = ctypes.WINFUNCTYPE(self.WT.BOOL, self.WT.HWND, self.WT.LPARAM)
        def visitor(hwnd, extra):
            if not self.u.IsWindowVisible(hwnd):
                return True
            pid = self.window_pid(hwnd)
            if not pid:
                return True
            path = self.path_for_pid(pid)
            if not path or not is_game_exe(path):
                return True
            n = self.u.GetWindowTextLengthW(hwnd)
            title = ctypes.create_unicode_buffer(max(n + 1, 1))
            self.u.GetWindowTextW(hwnd, title, len(title))
            # Blank-title helper windows are not game UIs; no screenshot from them.
            if title.value.strip():
                windows.append(GameWindow(int(hwnd), int(pid), title.value, path,
                                          self.process_started(int(pid))))
            return True
        cb = CALLBACK(visitor)
        self.u.EnumWindows(cb, 0)
        return windows

    def verify_live(self, binding: GameWindow, box_name: str,
                    box_for_pid: Callable[[int], str | None]) -> bool:
        """Before (re)capture: verify HWND->PID, exe path and sandbox box."""
        try:
            pid = self.window_pid(binding.hwnd)
            if pid != binding.pid:
                return False
            path = self.path_for_pid(pid)
            if not path or path.casefold() != binding.executable_path.casefold():
                return False
            if binding.process_started is not None:
                started = getattr(self, "process_started", None)
                current = started(pid) if callable(started) else None
                if current != binding.process_started:
                    return False  # same PID number, different (restarted) process
            box = box_for_pid(pid)
            return box is not None and box.casefold() == box_name.casefold()
        except (OSError, RuntimeError):
            return False
