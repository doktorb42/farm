"""Recording what the operator does in the game, so PEva can learn a new
routine from real data (screens + where you clicked + what was written there).

Started by hand from "Diagnostyka". Saved only locally under
diagnostics/record_<time>/. Only clicks inside the verified PEva game window
are recorded and only the game window's picture is saved. While recording,
PEva's own hands are paused, so every click recorded is the operator's.
"""
from __future__ import annotations

import json
import queue
import threading
import time
from dataclasses import dataclass
from pathlib import Path

MAX_STEPS = 300
MAX_SECONDS = 45 * 60
DRAG_PX = 12          # press -> release farther than this = drag (map pan, carousel swipe)
NEAR_PX = 140         # words this close to the click are listed as "what you clicked"


@dataclass
class Press:
    """One finished click or drag in screen pixels."""
    x0: int
    y0: int
    x1: int
    y1: int
    t: float
    held: float

    @property
    def drag(self) -> bool:
        return abs(self.x1 - self.x0) > DRAG_PX or abs(self.y1 - self.y0) > DRAG_PX


class PressTracker:
    """Left-button down/up edges from polled (pressed, cursor) samples."""

    def __init__(self) -> None:
        self.down: tuple[int, int, float] | None = None

    def sample(self, pressed: bool, pos: tuple[int, int], t: float) -> Press | None:
        if pressed and self.down is None:
            self.down = (pos[0], pos[1], t)
            return None
        if not pressed and self.down is not None:
            x0, y0, t0 = self.down
            self.down = None
            return Press(x0, y0, pos[0], pos[1], t0, t - t0)
        return None


def to_image(x: int, y: int, client, size) -> tuple[float, float] | None:
    """Screen px -> picture px of the game client; None when outside it."""
    l, t, r, b = client
    if not (l <= x < r and t <= y < b) or r <= l or b <= t:
        return None
    w, h = size
    return (x - l) * w / (r - l), (y - t) * h / (b - t)


def nearby(words, x: float, y: float, r: float = NEAR_PX) -> list:
    """Words around a point, closest first."""
    def dist(w):
        dx = max(w.x - x, 0, x - (w.x + w.w))
        dy = max(w.y - y, 0, y - (w.y + w.h))
        return (dx * dx + dy * dy) ** 0.5
    return sorted((w for w in words if dist(w) <= r), key=dist)


def describe(step: dict) -> str:
    """One line of the human-readable steps.txt."""
    kind = (f"kółko {step['wheel']:+d}" if step.get("wheel") else
            "przeciągnięcie" if step["drag"] else "klik")
    s = f"{step['n']:03d}  +{step['t']:7.1f}s  {kind} ({step['x']:.0f},{step['y']:.0f})" \
        f" = ({step['rx']:.3f}, {step['ry']:.3f})"
    if step["drag"]:
        s += f" → ({step['x1']:.0f},{step['y1']:.0f})"
    if step.get("near"):
        s += "  przy: " + " | ".join(step["near"][:6])
    return s


class Recorder:
    """Polls the mouse, keeps the last game picture, writes each step."""

    def __init__(self, out_dir: Path, bound, grab, ocr, mouse, on_step=None, wheel=None) -> None:
        self.dir = out_dir
        self.bound = bound              # () -> (hwnd, client rect) of the verified game window, or None
        self.grab = grab                # frame_after(after, timeout)
        self.ocr = ocr                  # ocr_words(img)
        self.mouse = mouse              # () -> (left_pressed, (x, y))
        self.on_step = on_step
        self.wheel_hook = wheel          # start(callback(x, y, notches)) -> stop(); mouse wheel (map zoom)
        self.wheel_stop = None
        self.wheel_events: list = []
        self.wheel_lock = threading.Lock()
        self.steps = 0
        self.stop_flag = threading.Event()
        self.q: queue.Queue = queue.Queue()
        self.last_frame = None
        self.start = time.monotonic()
        self.threads: list[threading.Thread] = []

    # -- life ----------------------------------------------------------------
    def begin(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        if self.wheel_hook is not None:
            def on_wheel(x, y, notches):
                with self.wheel_lock:
                    self.wheel_events.append((time.monotonic(), x, y, notches))
            try:
                self.wheel_stop = self.wheel_hook(on_wheel)
            except OSError:
                self.wheel_stop = None
        for fn, name in ((self._frames, "peva-rec-frames"), (self._mouse, "peva-rec-mouse"),
                         (self._writer, "peva-rec-writer")):
            th = threading.Thread(target=fn, daemon=True, name=name)
            th.start()
            self.threads.append(th)

    def end(self) -> None:
        if self.stop_flag.is_set():
            return
        self.stop_flag.set()
        if self.wheel_stop is not None:
            try:
                self.wheel_stop()
            except OSError:
                pass
        img = self.grab(time.monotonic() - 0.3, 1.0)
        if img is not None:
            self.q.put(("final", img))
        self.q.put(None)

    @property
    def running(self) -> bool:
        return not self.stop_flag.is_set()

    # -- threads ---------------------------------------------------------------
    def _frames(self) -> None:
        while not self.stop_flag.is_set():
            img = self.grab(time.monotonic() - 0.4, 0.2)
            if img is not None:
                self.last_frame = img
            time.sleep(0.15)

    def _mouse(self) -> None:
        tr = PressTracker()
        before = None
        while not self.stop_flag.is_set():
            if time.monotonic() - self.start > MAX_SECONDS or self.steps >= MAX_STEPS:
                self.end()
                return
            try:
                pressed, pos = self.mouse()
            except OSError:
                time.sleep(0.05)
                continue
            if pressed and tr.down is None:
                before = self.last_frame          # what the screen looked like right before the click
            p = tr.sample(pressed, pos, time.monotonic())
            if p is not None and before is not None:
                b = self.bound()
                if b is not None:
                    at = to_image(p.x0, p.y0, b[1], before.size)
                    if at is not None:
                        end = to_image(p.x1, p.y1, b[1], before.size) or at
                        self.steps += 1
                        self.q.put(("step", self.steps, p, at, end, before))
            self._flush_wheel()
            time.sleep(0.015)

    def _flush_wheel(self) -> None:
        """A burst of wheel notches (map zoom) becomes one step, 0.4 s after the last one."""
        with self.wheel_lock:
            ev = self.wheel_events
            if not ev or time.monotonic() - ev[-1][0] < 0.4:
                return
            self.wheel_events = []
        img, b = self.last_frame, self.bound()
        if img is None or b is None:
            return
        t0, x, y, _ = ev[0]
        at = to_image(x, y, b[1], img.size)
        if at is None:
            return
        self.steps += 1
        self.q.put(("step", self.steps, Press(x, y, x, y, t0, 0.0), at, at, img, sum(e[3] for e in ev)))

    def _writer(self) -> None:
        log = (self.dir / "steps.jsonl").open("a", encoding="utf-8")
        txt = (self.dir / "steps.txt").open("a", encoding="utf-8")
        try:
            while True:
                item = self.q.get()
                if item is None:
                    return
                if item[0] == "final":
                    self._save(item[1], "final", [])
                    continue
                _, n, p, at, end, img = item[:6]
                wheel = item[6] if len(item) > 6 else 0
                words = self._save(img, f"step_{n:03d}", [at])
                W, H = img.size
                step = {"n": n, "t": round(p.t - self.start, 2), "x": at[0], "y": at[1],
                        "rx": at[0] / W, "ry": at[1] / H, "drag": p.drag, "x1": end[0], "y1": end[1],
                        "held_s": round(p.held, 2), "size": [W, H], "wheel": wheel,
                        "near": [w.text for w in nearby(words, *at)],
                        "words": [[w.text, round(w.x), round(w.y), round(w.w), round(w.h)] for w in words]}
                log.write(json.dumps(step, ensure_ascii=False) + "\n")
                log.flush()
                txt.write(describe(step) + "\n")
                txt.flush()
                if self.on_step:
                    self.on_step(n, step)
        finally:
            log.close()
            txt.close()

    def _save(self, img, name: str, marks) -> list:
        try:
            img.save(self.dir / f"{name}.png")
        except OSError:
            pass
        try:
            from PIL import ImageDraw
            if marks:
                m = img.convert("RGB").copy()
                d = ImageDraw.Draw(m)
                for x, y in marks:
                    d.ellipse((x - 14, y - 14, x + 14, y + 14), outline=(255, 0, 255), width=3)
                m.save(self.dir / f"{name}_click.jpg", quality=80)
        except (OSError, ImportError):
            pass
        try:
            return list(self.ocr(img))
        except Exception:  # noqa: BLE001 - OCR missing must not stop recording
            return []


def win_mouse():
    """(left button down, cursor) on Windows."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.GetAsyncKeyState.restype = ctypes.c_short
    u.GetSystemMetrics.restype = ctypes.c_int
    swapped = bool(u.GetSystemMetrics(23))          # SM_SWAPBUTTON
    vk = 0x02 if swapped else 0x01

    def read():
        p = wintypes.POINT()
        u.GetCursorPos(ctypes.byref(p))
        return bool(u.GetAsyncKeyState(vk) & 0x8000), (p.x, p.y)
    return read


def win_wheel_hook(callback):
    """Low-level mouse hook for the wheel only (WM_MOUSEWHEEL): callback(x, y, notches).
    Returns stop(). Windows only; used by the operator's recording."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.WinDLL("user32", use_last_error=True)
    k = ctypes.WinDLL("kernel32", use_last_error=True)

    class MSLL(ctypes.Structure):
        _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("extra", ctypes.c_void_p)]

    PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
    u.CallNextHookEx.restype = ctypes.c_ssize_t
    u.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    u.SetWindowsHookExW.restype = ctypes.c_void_p
    u.SetWindowsHookExW.argtypes = [ctypes.c_int, PROC, ctypes.c_void_p, wintypes.DWORD]
    state = {"tid": None, "hook": None}

    @PROC
    def proc(code, wparam, lparam):
        if code == 0 and wparam == 0x020A:                      # WM_MOUSEWHEEL
            m = ctypes.cast(lparam, ctypes.POINTER(MSLL)).contents
            delta = ctypes.c_short(m.mouseData >> 16).value
            try:
                callback(m.pt.x, m.pt.y, int(delta / 120) or (1 if delta > 0 else -1))
            except Exception:  # noqa: BLE001 - never break the user's mouse
                pass
        return u.CallNextHookEx(None, code, wparam, lparam)

    ready = threading.Event()

    def loop():
        state["tid"] = k.GetCurrentThreadId()
        state["hook"] = u.SetWindowsHookExW(14, proc, None, 0)  # WH_MOUSE_LL
        ready.set()
        msg = wintypes.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass
        if state["hook"]:
            u.UnhookWindowsHookEx(ctypes.c_void_p(state["hook"]))

    th = threading.Thread(target=loop, daemon=True, name="peva-rec-wheel")
    th.start()
    ready.wait(2.0)

    def stop():
        if state["tid"]:
            u.PostThreadMessageW(state["tid"], 0x0012, 0, 0)        # WM_QUIT
    return stop
