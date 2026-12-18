"""Window-bound, read-only capture. No desktop crops or title-based selection.

WindowsCapture 2.0.1 takes window_hwnd (HWND), not the duplicate LastZ title.
Never save image frames to disk; the latest frame lives only in RAM.

Every accepted frame is cropped to the game's CONTENT area (client area
without title bar/borders, then without black letterbox bars) so that
calibration coordinates do not drift when the window is resized.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np
from PIL import Image

from peva.windows.geometry import Box, ContentCrop, client_crop, trim_black_margins


def wgc_options(hwnd: int, hide_cursor: bool = True) -> dict[str, object]:
    """Platform-compatible WGC settings for one already-verified window.

    None is the Windows default, NOT False: on Windows 10, explicitly
    toggling the capture border / minimum update interval fails (needs
    build 20348+). The cursor CAN be hidden on Win10 2004+ (build 19041+,
    IsCursorCaptureEnabled), and it must be: a visible mouse pointer over
    an icon or chat line ruins template matching and OCR.
    """
    if hwnd <= 0:
        raise ValueError("Niepoprawne HWND")
    return {
        "cursor_capture": False if hide_cursor else None,
        "draw_border": None,
        "monitor_index": None,
        "window_name": None,
        "window_hwnd": hwnd,
        "minimum_update_interval": None,
    }


@dataclass(frozen=True)
class CapturedPreview:
    image: Image.Image                 # downscaled content for the panel
    width: int                         # content width (px)
    height: int                        # content height (px)
    sampled_at: float                  # time.monotonic() at callback
    session: int
    analysis_image: Image.Image | None = None   # full-res content, RAM only
    crop_mode: str = "full-frame"      # client | client-scaled | full-frame
    frame_size: tuple[int, int] = (0, 0)
    client_size: tuple[int, int] = (0, 0)   # client area in frame pixels


@dataclass(frozen=True)
class CaptureStatistics:
    callbacks: int
    preview_frames: int
    started_at: float
    last_callback_at: float | None
    last_preview_at: float | None
    last_brightness: float | None
    convert_ms: float | None = None          # last BGRA->content conversion time
    dropped_small: int = 0
    last_content_change_at: float | None = None   # for 'frozen image' warning
    crop_mode: str = "—"
    cursor_hidden: bool | None = None
    settling: bool = False                    # waiting after restore/resize
    settle_events: int = 0
    black_band_rows: int = 0                  # near-black full rows at the bottom of content


class MarginStabilizer:
    """Adopt a new black-bar trim only after it repeats N times (fades and
    dark loading screens must not jitter the content box)."""
    def __init__(self, repeats: int = 3) -> None:
        self.repeats = repeats
        self.current: Box | None = None
        self.candidate: Box | None = None
        self.count = 0
        self.dims: tuple[int, int] | None = None

    def update(self, proposal: Box, dims: tuple[int, int] | None = None) -> Box:
        if dims is not None and dims != self.dims:
            # Window/client size changed: an old trim box is meaningless.
            self.reset()
            self.dims = dims
        if self.current is None:
            self.current = proposal
            return proposal
        if proposal == self.current:
            self.candidate, self.count = None, 0
            return self.current
        if proposal == self.candidate:
            self.count += 1
        else:
            self.candidate, self.count = proposal, 1
        if self.count >= self.repeats:
            self.current, self.candidate, self.count = proposal, None, 0
        return self.current

    def reset(self) -> None:
        self.current, self.candidate, self.count = None, None, 0
        self.dims = None


def frame_to_content(bgra: np.ndarray, geometry: tuple[Box, Box] | None,
                     margins: MarginStabilizer | None = None) -> tuple[np.ndarray, ContentCrop]:
    """Pure: WGC BGRA window frame -> RGB content array + how it was cropped."""
    h, w = bgra.shape[:2]
    crop = client_crop(w, h, *(geometry if geometry else (None, None)))
    l, t, r, b = crop.box
    client = bgra[t:b, l:r]
    # Cheap luminance proxy for margin detection (green channel, BGRA order).
    trim = trim_black_margins(client[:, :, 1])
    if margins is not None:
        trim = margins.update(trim, (client.shape[1], client.shape[0]))
    tl, tt, tr, tb = trim
    content = client[tt:tb, tl:tr, 2::-1]      # BGRA -> RGB view
    return np.ascontiguousarray(content), crop


def bottom_black_rows(rgb: np.ndarray, threshold: int = 10, max_rows: int = 400) -> int:
    """Number of (almost) fully black rows at the bottom of the content.
    A band that persists is the symptom of a stale WGC session after the
    window was minimised/restored (user report 16.11)."""
    h = rgb.shape[0]
    n = 0
    for y in range(h - 1, max(-1, h - 1 - max_rows), -1):
        row = rgb[y, ::4, 1]
        if float((row <= threshold).mean()) < 0.995:
            break
        n += 1
    return n


class WindowCaptureReader:
    def __init__(self, hwnd: int, session: int, preview_size: tuple[int, int],
                 interval_ms: int = 250,
                 geometry_provider: Callable[[int], tuple[Box, Box] | None] | None = None,
                 settle_seconds: float = 1.0, gap_seconds: float = 1.5) -> None:
        self.hwnd = hwnd
        self.session = session
        self.preview_size = preview_size
        self.interval = interval_ms / 1000.0
        self.geometry_provider = geometry_provider
        self._lock = threading.Lock()
        self._preview: Optional[CapturedPreview] = None
        self._last = 0.0
        self._control = None
        self._capture = None
        self._closed = False
        self._running = False
        self._error = ""
        self._started_at = time.monotonic()
        self._callbacks = 0
        self._preview_frames = 0
        self._dropped_small = 0
        self._last_callback_at: float | None = None
        self._last_preview_at: float | None = None
        self._last_brightness: float | None = None
        self._convert_ms: float | None = None
        self._signature: np.ndarray | None = None
        self._last_content_change_at: float | None = None
        self._crop_mode = "—"
        self._margins = MarginStabilizer()
        # After a minimise/restore (callback gap) or a window/frame size change,
        # the first frames can be half-drawn by Unity (black band at the bottom).
        # Such frames are counted but never published until things settle.
        self.settle_seconds = settle_seconds
        self.gap_seconds = gap_seconds
        self._settle_until = 0.0
        self._settle_frames = 0
        self._settle_events = 0
        self._last_dims: tuple | None = None
        self._black_band_rows = 0
        self._cursor_hidden: bool | None = None
        self._prev_callback_at: float | None = None

    @property
    def error(self) -> str:
        with self._lock:
            return self._error

    @property
    def closed(self) -> bool:
        with self._lock:
            return self._closed

    @property
    def running(self) -> bool:
        with self._lock:
            return self._running and not self._closed and not self._error

    def get_latest(self) -> Optional[CapturedPreview]:
        with self._lock:
            return self._preview

    def get_statistics(self) -> CaptureStatistics:
        with self._lock:
            return CaptureStatistics(
                self._callbacks, self._preview_frames,
                self._started_at, self._last_callback_at,
                self._last_preview_at, self._last_brightness,
                self._convert_ms, self._dropped_small,
                self._last_content_change_at, self._crop_mode, self._cursor_hidden,
                self._settle_until > 0.0, self._settle_events, self._black_band_rows,
            )

    def process_frame(self, bgra: np.ndarray | None, now: float) -> bool:
        """Convert one WGC frame. Separated from the WGC callback so it can be
        tested offline with synthetic frames. Returns True if accepted."""
        with self._lock:
            if self._closed:
                return False
            self._callbacks += 1
            prev = self._prev_callback_at
            self._prev_callback_at = now
            self._last_callback_at = now
            if prev is not None and now - prev >= self.gap_seconds:
                self._begin_settle(now)          # e.g. restored after minimise
        if now - self._last < self.interval and not self._settling(now):
            return False
        self._last = now
        if bgra is None or bgra.ndim != 3 or bgra.shape[0] < 50 or bgra.shape[1] < 50:
            with self._lock:
                self._dropped_small += 1
            return False
        t0 = time.perf_counter()
        geometry = None
        if self.geometry_provider is not None:
            try:
                geometry = self.geometry_provider(self.hwnd)
            except (OSError, RuntimeError, ValueError):
                geometry = None
        dims = (bgra.shape[1], bgra.shape[0], geometry)
        if self._last_dims is not None and dims != self._last_dims:
            with self._lock:
                self._begin_settle(now)          # resized / moved between monitors
        self._last_dims = dims
        if self._settling(now):
            with self._lock:
                self._settle_frames += 1
                if now < self._settle_until or self._settle_frames < 2:
                    return False
                self._settle_until = 0.0         # settled: publish from now on
            self._margins.reset()
        content, crop = frame_to_content(bgra, geometry, self._margins)
        if content.shape[0] < 50 or content.shape[1] < 50:
            with self._lock:
                self._dropped_small += 1
            return False
        band = bottom_black_rows(content)
        analysis_image = Image.fromarray(content)
        img = analysis_image.copy()
        img.thumbnail(self.preview_size, Image.Resampling.BILINEAR)
        sig = np.asarray(img.convert("L").resize((32, 18), Image.Resampling.BILINEAR), dtype=np.int16)
        brightness = round(float(sig.mean()), 1)
        convert_ms = (time.perf_counter() - t0) * 1000.0
        with self._lock:
            if self._closed:
                return False
            if self._signature is None or float(np.abs(sig - self._signature).mean()) > 0.5:
                self._last_content_change_at = now
            self._signature = sig
            self._preview = CapturedPreview(img, analysis_image.width, analysis_image.height,
                                            now, self.session, analysis_image, crop.mode,
                                            (bgra.shape[1], bgra.shape[0]),
                                            (crop.box[2] - crop.box[0], crop.box[3] - crop.box[1]))
            self._preview_frames += 1
            self._last_preview_at = now
            self._last_brightness = brightness
            self._convert_ms = convert_ms
            self._crop_mode = crop.mode
            self._black_band_rows = band
        return True

    def _begin_settle(self, now: float) -> None:
        """Caller holds the lock. Forget the old picture and wait."""
        if self.settle_seconds <= 0:
            return
        self._settle_until = now + self.settle_seconds
        self._settle_frames = 0
        self._settle_events += 1
        self._preview = None

    def _settling(self, now: float) -> bool:
        return self._settle_until > 0.0

    def start(self) -> None:
        try:
            from windows_capture import WindowsCapture
        except ImportError as e:
            raise RuntimeError("Brak bibliotek podglądu. Uruchom: python -m pip install -r requirements.txt") from e

        # Never request OS-unsupported WGC toggles (Windows 10 build 19045).
        # Try with the cursor hidden; only if the OS refuses the cursor toggle,
        # fall back to the default (visible cursor) and report it.
        for hide in (True, False):
            try:
                capture = WindowsCapture(**wgc_options(self.hwnd, hide_cursor=hide))
                self._register(capture)
                control = capture.start_free_threaded()
            except Exception as e:  # noqa: BLE001 - library raises plain Exception
                if hide and "cursor" in str(e).lower():
                    continue
                with self._lock:
                    self._closed = True
                raise RuntimeError(f"WGC nie wystartowało dla HWND {self.hwnd}: {e}") from e
            self._control = control
            self._capture = capture  # retain strong reference until stopped
            with self._lock:
                self._cursor_hidden = hide
                self._running = True
            return

    def _register(self, capture) -> None:
        @capture.event
        def on_frame_arrived(frame, capture_control):
            try:
                # BGRA pixels are ephemeral; process_frame copies before returning.
                self.process_frame(frame.frame_buffer, time.monotonic())
            except Exception as e:      # noqa: BLE001 - never let WGC thread die silently
                with self._lock:
                    self._error = f"Błąd klatki: {type(e).__name__}: {e}"
                capture_control.stop()

        @capture.event
        def on_closed():
            with self._lock:
                self._closed = True
                self._running = False

    def stop(self) -> None:
        with self._lock:
            self._closed = True
            self._running = False
            self._preview = None
        control = self._control
        self._control = None
        if control:
            try:
                control.stop()
            except Exception:
                pass
        self._capture = None
