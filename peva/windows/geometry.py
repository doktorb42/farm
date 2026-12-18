"""Pure geometry: turn a WGC *window* frame into the game's *content* area.

WGC window capture contains the title bar and borders (Windows 10). If we
calibrated on that, every resize would shift normalised coordinates because
the title bar has a fixed pixel height. We therefore:
  1. crop to the client area (from GetClientRect/ClientToScreen vs DWM bounds),
  2. trim uniform black letterbox/pillarbox bars Unity may add.
Everything here is testable offline; no Windows calls.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

Box = tuple[int, int, int, int]   # left, top, right, bottom (exclusive)


@dataclass(frozen=True)
class ContentCrop:
    box: Box            # in frame pixels
    mode: str           # "client" | "client-scaled" | "full-frame"

    @property
    def verified(self) -> bool:
        return self.mode in ("client", "client-scaled")


def client_crop(frame_w: int, frame_h: int, window: Box | None, client: Box | None,
                tolerance_px: int = 2) -> ContentCrop:
    """Map the client rectangle (screen px) into frame pixels.

    exact match  -> 'client'
    uniform scale (e.g. DPI virtualisation) -> 'client-scaled'
    anything inconsistent -> 'full-frame' (caller must treat ROIs as unverified)
    """
    full = ContentCrop((0, 0, frame_w, frame_h), "full-frame")
    if window is None or client is None or frame_w <= 0 or frame_h <= 0:
        return full
    wl, wt, wr, wb = window
    cl, ct, cr, cb = client
    ww, wh = wr - wl, wb - wt
    if ww <= 0 or wh <= 0 or cr <= cl or cb <= ct:
        return full
    # Client must lie inside the window bounds (allow tiny DWM rounding).
    if cl < wl - tolerance_px or ct < wt - tolerance_px or cr > wr + tolerance_px or cb > wb + tolerance_px:
        return full
    if abs(ww - frame_w) <= tolerance_px and abs(wh - frame_h) <= tolerance_px:
        sx = sy = 1.0
        mode = "client"
    else:
        sx, sy = frame_w / ww, frame_h / wh
        if abs(sx - sy) > 0.02:
            return full
        mode = "client-scaled"
    left = int(round((cl - wl) * sx))
    top = int(round((ct - wt) * sy))
    right = int(round((cr - wl) * sx))
    bottom = int(round((cb - wt) * sy))
    left, top = max(0, left), max(0, top)
    right, bottom = min(frame_w, right), min(frame_h, bottom)
    if right - left < 50 or bottom - top < 50:
        return full
    return ContentCrop((left, top, right, bottom), mode)


def trim_black_margins(gray: np.ndarray, threshold: int = 10,
                       max_fraction: float = 0.3) -> Box:
    """Return box without uniform near-black bars on any side.

    A row/column counts as a bar only if (almost) all its pixels are dark,
    so a dark game scene is not trimmed. Never trims more than max_fraction
    per side (protects against all-black loading screens).
    """
    h, w = gray.shape[:2]
    if h < 8 or w < 8:
        return (0, 0, w, h)
    dark = gray <= threshold
    row_dark = dark.mean(axis=1) >= 0.995
    col_dark = dark.mean(axis=0) >= 0.995
    if row_dark.all() or col_dark.all():
        return (0, 0, w, h)          # fully black frame: nothing reliable to trim

    def run(flags: np.ndarray) -> int:
        n = 0
        for f in flags:
            if not f:
                break
            n += 1
        return n

    top = min(run(row_dark), int(h * max_fraction))
    bottom = min(run(row_dark[::-1]), int(h * max_fraction))
    left = min(run(col_dark), int(w * max_fraction))
    right = min(run(col_dark[::-1]), int(w * max_fraction))
    # Real letterbox/pillarbox bars are SYMMETRIC. A dark strip on one side
    # only (dark UI bar, dark scene edge) is game content and must not be cut:
    # cutting it made the "content size" depend on what the scene showed.
    if abs(top - bottom) > 2 or min(top, bottom) < 3:
        top = bottom = 0
    if abs(left - right) > 2 or min(left, right) < 3:
        left = right = 0
    return (left, top, w - right, h - bottom)
