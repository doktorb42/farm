"""Synthetic, Last-Z-like test screens. NO real screenshots are used.

UI is laid out like a Unity Canvas with CanvasScaler 'Scale With Screen Size'
(match = height by default): element sizes scale with window height and are
anchored to screen edges, so their *normalised* positions move when the
aspect ratio changes - exactly what breaks naive fixed-coordinate matching.
"""
from __future__ import annotations

import cv2
import numpy as np
from PIL import Image

REF_H = 540


def _scale(h: int, w: int, match: str) -> float:
    if match == "width":
        return w / 960
    return h / REF_H


def _button(arr, x, y, size, icon: str):
    s = size
    cv2.rectangle(arr, (x, y), (x + s, y + s), (40, 70, 120), -1)
    cv2.rectangle(arr, (x, y), (x + s, y + s), (230, 200, 90), max(2, s // 18))
    cx, cy, r = x + s // 2, y + s // 2, int(s * 0.32)
    if icon == "world":       # shown on BASE: go to world map
        cv2.circle(arr, (cx, cy), r, (90, 200, 250), -1)
        cv2.line(arr, (cx - r, cy), (cx + r, cy), (20, 60, 90), max(1, s // 25))
        cv2.ellipse(arr, (cx, cy), (r // 2, r), 0, 0, 360, (20, 60, 90), max(1, s // 25))
    elif icon == "house":     # shown on MAP: go back to base
        pts = np.array([[cx, cy - r], [cx + r, cy], [cx + r // 2, cy],
                        [cx + r // 2, cy + r], [cx - r // 2, cy + r],
                        [cx - r // 2, cy], [cx - r, cy]], np.int32)
        cv2.fillPoly(arr, [pts], (250, 220, 120))
    elif icon == "close":     # shown on CHAT
        cv2.line(arr, (cx - r, cy - r), (cx + r, cy + r), (250, 250, 250), max(2, s // 10))
        cv2.line(arr, (cx + r, cy - r), (cx - r, cy + r), (250, 250, 250), max(2, s // 10))


def render(scene: str, w: int = 960, h: int = 540, *, timer: int = 0,
           match: str = "height", badge: bool = False, chat_lines: int = 3,
           seed: int = 7, tab: str | None = None, subtab: str | None = None) -> Image.Image:
    rng = np.random.default_rng({"BAZA": 1, "MAPA": 2, "CZAT": 3, "POPUP": 4}.get(scene, 9) + seed)
    k = _scale(h, w, match)
    # Background texture, proportional to window (world/base art stretches).
    small = rng.integers(0, 255, (18, 32, 3), dtype=np.uint8)
    tint = {"BAZA": (60, 110, 50), "MAPA": (40, 70, 120), "CZAT": (30, 30, 35),
            "POPUP": (90, 60, 40)}.get(scene, (50, 50, 50))
    bg = (small.astype(np.float32) * 0.35 + np.array(tint, np.float32)).clip(0, 255).astype(np.uint8)
    arr = cv2.resize(bg, (w, h), interpolation=cv2.INTER_NEAREST)
    arr = np.ascontiguousarray(arr)

    # Top-left resource bar with a ticking timer (dynamic content!).
    bar_w, bar_h = int(260 * k), int(34 * k)
    cv2.rectangle(arr, (int(8 * k), int(8 * k)), (int(8 * k) + bar_w, int(8 * k) + bar_h), (20, 20, 20), -1)
    cv2.putText(arr, f"{timer // 60:02d}:{timer % 60:02d}  {1234 + timer * 7}",
                (int(14 * k), int(34 * k)), cv2.FONT_HERSHEY_SIMPLEX, 0.7 * k, (250, 250, 250),
                max(1, int(2 * k)))

    size = int(78 * k)
    bx, by = w - size - int(12 * k), h - size - int(12 * k)     # bottom-right anchored
    if scene == "BAZA":
        _button(arr, bx, by, size, "world")
    elif scene == "MAPA":
        _button(arr, bx, by, size, "house")
    elif scene == "CZAT":
        # Chat panel: header band + bubbles; close button top-right anchored.
        cv2.rectangle(arr, (0, 0), (w, int(60 * k)), (70, 50, 30), -1)
        cv2.putText(arr, "CHAT", (int(20 * k), int(42 * k)), cv2.FONT_HERSHEY_DUPLEX,
                    1.0 * k, (240, 230, 200), max(1, int(2 * k)))
        _button(arr, w - int(56 * k), int(4 * k), int(52 * k), "close")
        for i in range(chat_lines):
            y = int((90 + i * 70) * k)
            cv2.rectangle(arr, (int(30 * k), y), (int(30 * k) + int(420 * k), y + int(50 * k)),
                          (235, 235, 235), -1)
            cv2.putText(arr, f"player{i}: hello {i}", (int(40 * k), y + int(33 * k)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7 * k, (20, 20, 20), max(1, int(2 * k)))
        if tab is not None:
            _tabs(arr, k, tab, subtab)
    elif scene == "POPUP":
        cv2.rectangle(arr, (w // 4, h // 4), (3 * w // 4, 3 * h // 4), (200, 180, 140), -1)

    # Chat icon + optional red badge, bottom-left anchored (BAZA/MAPA only).
    if scene in ("BAZA", "MAPA"):
        cx, cy = int(40 * k), h - int(40 * k)
        cv2.circle(arr, (cx, cy), int(24 * k), (230, 230, 230), -1)
        if badge:
            cv2.circle(arr, (cx + int(18 * k), cy - int(18 * k)), int(8 * k), (255, 0, 0), -1)
    return Image.fromarray(arr)


TABS = ("Duel", "World", "Alliance", "Friend Post", "Private Chat")
SUBTABS = ("Private Chat", "Group Chat")
TAB_BAR = (300, 64, 360, 24)      # x, y, w, h at the 960x540 reference (centre-anchored panel)
SUBTAB_BAR = (300, 92, 360, 20)


def _tabs(arr, k, tab, subtab):
    """Tab row like Last Z: inactive tabs grey-beige, active one lighter and
    less saturated; Private/Group sub-row: active orange, inactive grey."""
    h, w = arr.shape[:2]
    def box(b):
        x, y, bw, bh = b
        cx = w / 2 + (x + bw / 2 - 480) * k      # centred panel, scales with height
        return int(cx - bw * k / 2), int(y * k), int(bw * k), int(bh * k)
    x, y, bw, bh = box(TAB_BAR)
    tw = bw / len(TABS)
    for i, name in enumerate(TABS):
        col = (225, 222, 215) if name == tab else (170, 160, 140)
        cv2.rectangle(arr, (int(x + i * tw) + 1, y), (int(x + (i + 1) * tw) - 2, y + bh), col, -1)
        cv2.putText(arr, name[:6], (int(x + i * tw) + 4, y + int(bh * 0.7)), cv2.FONT_HERSHEY_SIMPLEX,
                    0.3 * k, (60, 50, 40), 1)
    if tab == "Private Chat" and subtab is not None:
        x, y, bw, bh = box(SUBTAB_BAR)
        sw = bw / 2
        for i, name in enumerate(SUBTABS):
            col = (240, 170, 60) if name == subtab else (190, 188, 185)
            cv2.rectangle(arr, (int(x + i * sw) + 1, y), (int(x + (i + 1) * sw) - 2, y + bh), col, -1)


def bar_rect(which: str = "tabs"):
    """Normalised Rect of a tab bar for a 16:9 window (centre panel)."""
    from peva.eyes.vision import Rect
    x, y, bw, bh = TAB_BAR if which == "tabs" else SUBTAB_BAR
    return Rect(x / 960, y / 540, bw / 960, bh / 540)


def in_window(content: Image.Image, title_bar: int = 31, border: int = 1,
              letterbox: tuple[int, int] = (0, 0)) -> tuple[np.ndarray, tuple, tuple]:
    """Wrap content like a WGC window frame: title bar, border, optional black
    bars (lx, ly) inside the client area. Returns (BGRA frame, window_box,
    client_box) with screen coords offset by (100, 50)."""
    c = np.asarray(content.convert("RGB"))
    lx, ly = letterbox
    ch, cw = c.shape[0] + 2 * ly, c.shape[1] + 2 * lx
    client = np.zeros((ch, cw, 3), np.uint8)
    client[ly:ly + c.shape[0], lx:lx + c.shape[1]] = c
    fh, fw = ch + title_bar + border, cw + 2 * border
    frame = np.full((fh, fw, 3), (200, 200, 205), np.uint8)
    frame[title_bar:title_bar + ch, border:border + cw] = client
    bgra = cv2.cvtColor(frame, cv2.COLOR_RGB2BGRA)
    ox, oy = 100, 50
    window_box = (ox, oy, ox + fw, oy + fh)
    client_box = (ox + border, oy + title_bar, ox + border + cw, oy + title_bar + ch)
    return bgra, window_box, client_box


SKINS = {   # fill, border (from the user's real skin samples, 16.11)
    "white": ((247, 244, 239), (200, 196, 190)),
    "green": ((184, 224, 173), (150, 190, 140)),
    "beige_gold": ((247, 235, 217), (150, 90, 50)),
    "pink_purple": ((247, 231, 220), (150, 60, 200)),
    "halloween": ((255, 199, 156), (120, 60, 160)),
    "christmas": ((255, 219, 214), (200, 30, 40)),
    "ice_blue": ((214, 248, 255), (90, 120, 160)),
}


def chat_list(messages, w=530, h=540, bg=(221, 215, 209), seed=3):
    """Synthetic conversation ROI. messages: list of (side, skin, text) or
    ("time", text). side: 'self' (right, PEva) or 'other' (left).
    Returns (image, truth) where truth lists (kind, side, box)."""
    rng = np.random.default_rng(seed)
    arr = np.full((h, w, 3), bg, np.uint8)
    truth = []
    y = 10
    for m in messages:
        if m[0] == "time":
            tw = 70
            cv2.putText(arr, m[1], (w // 2 - tw // 2, y + 10), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (130, 130, 135), 1)
            truth.append(("time", None, (w // 2 - tw // 2, y, tw, 12)))
            y += 28
            continue
        side, skin, text = m
        fill, border = SKINS[skin]
        tw = 12 + 8 * len(text)
        bw, bh = min(tw, w - 140), 30
        av = rng.integers(40, 255, (40, 40, 3), dtype=np.uint8)
        av[..., 0] = 230
        if side == "other":
            ax, bx = 8, 60
            nx = bx
        else:
            ax, bx = w - 48, w - 60 - bw
            nx = bx + bw - 150
        arr[y:y + 40, ax:ax + 40] = av                      # colourful avatar
        cv2.putText(arr, "LV.27 Player" if side == "other" else "LV.26 [ROXY]PEva", (nx, y + 11),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.38, (70, 60, 50), 1)
        by = y + 18
        cv2.rectangle(arr, (bx, by), (bx + bw, by + bh), fill, -1)
        cv2.rectangle(arr, (bx, by), (bx + bw, by + bh), border, 2)
        cv2.putText(arr, text, (bx + 8, by + 20), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (50, 50, 50), 1)
        truth.append(("bubble", side, (bx, by, bw, bh)))
        y += 18 + bh + 22
    return Image.fromarray(arr), truth
