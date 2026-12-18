"""Thin Windows layer for the hands: idle time, foreground, cursor, SendInput.

Only used by peva.hands.sender, which decides WHEN anything here may run.
Everything is a separate small function so the sender can be tested with a
fake implementation of the same interface (see tests/test_hands.py).
"""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0002, 0x0004
MOUSEEVENTF_MOVE, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0001, 0x0002, 0x0004
MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_VIRTUALDESK = 0x8000, 0x4000
VK_RETURN, VK_MENU, VK_F24 = 0x0D, 0x12, 0x87
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79
SW_RESTORE = 9

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


class OperatorIdle:
    """Windows counts PEva's own SendInput as "user input", so after every
    action the idle timer restarted and PEva waited for AFK again. This keeps
    the time of the operator's last REAL input: input whose timestamp falls
    inside PEva's own action window is not the operator's."""
    SLACK_MS = 400

    def __init__(self) -> None:
        self.own_until: int | None = None       # tick when PEva's last own input ended
        self.operator_last: int | None = None   # tick of the operator's last real input

    def mark_own(self, tick: int) -> None:
        self.own_until = tick

    def seconds(self, last_input: int, now: int) -> float:
        def signed(d: int) -> int:
            d &= 0xFFFFFFFF
            return d - 0x100000000 if d >= 0x80000000 else d
        ours = self.own_until is not None and signed(last_input - self.own_until) <= self.SLACK_MS
        if not ours or self.operator_last is None:
            self.operator_last = last_input
        return max(0, signed(now - self.operator_last)) / 1000.0


class WinInput:
    """Real implementation (Windows only)."""

    def __init__(self) -> None:
        self.u = ctypes.WinDLL("user32", use_last_error=True)
        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.u.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
        self.u.GetForegroundWindow.restype = wintypes.HWND
        self.u.SetForegroundWindow.argtypes = [wintypes.HWND]
        self.u.IsIconic.argtypes = [wintypes.HWND]
        self.u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        self.k.GetTickCount.restype = wintypes.DWORD
        self.idle = OperatorIdle()

    # -- state -------------------------------------------------------------
    def idle_seconds(self) -> float:
        info = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
        if not self.u.GetLastInputInfo(ctypes.byref(info)):
            return 0.0
        return self.idle.seconds(int(info.dwTime), int(self.k.GetTickCount()))

    def foreground(self) -> int:
        return int(self.u.GetForegroundWindow() or 0)

    def cursor(self) -> tuple[int, int]:
        p = wintypes.POINT()
        self.u.GetCursorPos(ctypes.byref(p))
        return p.x, p.y

    def is_minimized(self, hwnd: int) -> bool:
        return bool(self.u.IsIconic(hwnd))

    # -- actions -------------------------------------------------------------
    def activate(self, hwnd: int) -> bool:
        """Bring a window to the front. Windows only allows that right after
        user input, so a harmless F24 tap is sent first (Alt would open menus
        in the operator's program)."""
        if self.foreground() == hwnd:
            return True
        self._keys([(VK_F24, 0), (VK_F24, KEYEVENTF_KEYUP)])
        if self.is_minimized(hwnd):
            self.u.ShowWindow(hwnd, SW_RESTORE)
        self.u.SetForegroundWindow(hwnd)
        for _ in range(20):
            if self.foreground() == hwnd:
                return True
            time.sleep(0.02)
        return False

    def move(self, x: int, y: int) -> None:
        vx, vy = self.u.GetSystemMetrics(SM_XVIRTUALSCREEN), self.u.GetSystemMetrics(SM_YVIRTUALSCREEN)
        vw, vh = self.u.GetSystemMetrics(SM_CXVIRTUALSCREEN), self.u.GetSystemMetrics(SM_CYVIRTUALSCREEN)
        ax = round((x - vx) * 65535 / max(1, vw - 1))
        ay = round((y - vy) * 65535 / max(1, vh - 1))
        self._mouse(ax, ay, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK)

    def click(self) -> None:
        self._mouse(0, 0, MOUSEEVENTF_LEFTDOWN)
        time.sleep(0.09)                 # a real click lasts ~0.1 s; Unity may miss shorter ones
        self._mouse(0, 0, MOUSEEVENTF_LEFTUP)

    def press(self) -> None:
        self._mouse(0, 0, MOUSEEVENTF_LEFTDOWN)

    def release(self) -> None:
        self._mouse(0, 0, MOUSEEVENTF_LEFTUP)

    def type_text(self, text: str, check=lambda: True) -> bool:
        """Unicode keystrokes, one character at a time; `check()` before each
        character can abort (returns False)."""
        for ch in text:
            if not check():
                return False
            for unit in _utf16_units(ch):
                self._unicode(unit)
            time.sleep(0.03)
        return True

    def enter(self) -> None:
        self._keys([(VK_RETURN, 0), (VK_RETURN, KEYEVENTF_KEYUP)])

    def paste_text(self, text: str, check=None) -> bool:
        """Put `text` into the focused field with Ctrl+V. Unity's text field
        drops emoji typed as Unicode key events (they are 2 UTF-16 halves),
        pasting keeps them. The operator's clipboard text is put back."""
        from peva.hands.clipboard import WinClipboard
        clip = WinClipboard()
        saved = clip.get_text()
        if not clip.set_text(text):
            return False
        try:
            if check is not None and not check():
                return False
            self._keys([(0x11, 0), (0x56, 0), (0x56, KEYEVENTF_KEYUP), (0x11, KEYEVENTF_KEYUP)])
            time.sleep(0.25)
            return check() if check is not None else True
        finally:
            if saved is not None:
                clip.set_text(saved)

    def wheel(self, notches: int) -> None:
        """Mouse wheel at the cursor; negative = down (towards newer messages)."""
        i = INPUT(type=INPUT_MOUSE)
        i.mi = MOUSEINPUT(0, 0, ctypes.c_uint32(120 * notches).value, 0x0800, 0, 0)   # MOUSEEVENTF_WHEEL
        self._send([i])

    def escape(self) -> None:
        self._keys([(0x1B, 0), (0x1B, KEYEVENTF_KEYUP)])

    def clear_field(self) -> None:
        """Ctrl+A, Backspace: empties the focused text box (Unity/TMP supports it)."""
        self._keys([(0x11, 0), (0x41, 0), (0x41, KEYEVENTF_KEYUP), (0x11, KEYEVENTF_KEYUP)])
        time.sleep(0.03)
        self._keys([(0x08, 0), (0x08, KEYEVENTF_KEYUP)])

    def backspace(self, n: int) -> None:
        for _ in range(max(0, n)):
            self._keys([(0x08, 0), (0x08, KEYEVENTF_KEYUP)])
            time.sleep(0.01)

    # -- raw -----------------------------------------------------------------
    def _send(self, items: list[INPUT]) -> None:
        arr = (INPUT * len(items))(*items)
        self.u.SendInput(len(items), arr, ctypes.sizeof(INPUT))
        self.idle.mark_own(int(self.k.GetTickCount()))

    def _mouse(self, dx: int, dy: int, flags: int) -> None:
        i = INPUT(type=INPUT_MOUSE)
        i.mi = MOUSEINPUT(dx, dy, 0, flags, 0, 0)
        self._send([i])

    def _keys(self, seq: list[tuple[int, int]]) -> None:
        items = []
        for vk, flags in seq:
            i = INPUT(type=INPUT_KEYBOARD)
            i.ki = KEYBDINPUT(vk, 0, flags, 0, 0)
            items.append(i)
        self._send(items)

    def _unicode(self, unit: int) -> None:
        down, up = INPUT(type=INPUT_KEYBOARD), INPUT(type=INPUT_KEYBOARD)
        down.ki = KEYBDINPUT(0, unit, KEYEVENTF_UNICODE, 0, 0)
        up.ki = KEYBDINPUT(0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0)
        self._send([down, up])


def _utf16_units(ch: str) -> list[int]:
    data = ch.encode("utf-16-le")
    return [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]
