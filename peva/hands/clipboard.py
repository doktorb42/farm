"""Windows clipboard, text only (CF_UNICODETEXT). Used to read what the game's
"Copy" button put there and to give the operator their own text back."""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002


class WinClipboard:
    def __init__(self) -> None:
        self.u = ctypes.WinDLL("user32", use_last_error=True)
        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.u.OpenClipboard.argtypes = [wintypes.HWND]
        self.u.GetClipboardData.restype = wintypes.HANDLE
        self.u.GetClipboardData.argtypes = [wintypes.UINT]
        self.u.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        self.u.SetClipboardData.restype = wintypes.HANDLE
        self.k.GlobalLock.argtypes = [wintypes.HGLOBAL]
        self.k.GlobalLock.restype = ctypes.c_void_p
        self.k.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        self.k.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        self.k.GlobalAlloc.restype = wintypes.HGLOBAL

    def _open(self) -> bool:
        for _ in range(20):                     # another program may hold it for a moment
            if self.u.OpenClipboard(None):
                return True
            time.sleep(0.02)
        return False

    def get_text(self) -> str | None:
        """Text on the clipboard, "" if there is none, None if it can't be opened."""
        if not self._open():
            return None
        try:
            h = self.u.GetClipboardData(CF_UNICODETEXT)
            if not h:
                return ""
            p = self.k.GlobalLock(h)
            if not p:
                return ""
            try:
                return ctypes.wstring_at(p)
            finally:
                self.k.GlobalUnlock(h)
        finally:
            self.u.CloseClipboard()

    def set_text(self, text: str) -> bool:
        data = ctypes.create_unicode_buffer(text)
        size = ctypes.sizeof(data)
        if not self._open():
            return False
        try:
            self.u.EmptyClipboard()
            h = self.k.GlobalAlloc(GMEM_MOVEABLE, size)
            if not h:
                return False
            p = self.k.GlobalLock(h)
            ctypes.memmove(p, data, size)
            self.k.GlobalUnlock(h)
            return bool(self.u.SetClipboardData(CF_UNICODETEXT, h))
        finally:
            self.u.CloseClipboard()
