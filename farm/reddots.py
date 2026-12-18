"""Red notification badges ("6", or a plain red dot) on the side icons: something waits there.

The bot only looks (no tap of its own): a badge over a known icon makes that icon's task
due at once (Mail -> mail, Alliance -> gifts + donations, Hot Events -> free rewards,
Event Center -> events). A badge over an icon the bot has no task for is written down
once a day, so it is clear what else could be done.

Measured 10.12 (frames of the farm, 1280x720): the badge is a red circle 10-16 px, its
centre ~14 px right of the icon's label centre and 28-40 px above it.
"""
from __future__ import annotations

from peva.hands.verify import _norm

# the icon's label -> the bot's task(s)
TASKS = {
    "mail": ("mail",),
    "alliance": ("gifts", "techs"),
    "hotevents": ("freebies",),
    "eventcenter": ("events",),
}
LABELS = {"mail": "Mail", "alliance": "Alliance", "hotevents": "Hot Events", "eventcenter": "Event Center",
          "warehouse": "Warehouse", "hero": "Hero", "headquarters": "Headquarters", "stateruler": "State Ruler",
          "heroes": "Heroes", "world": "World"}


def dots(img, fill: float = 0.6, biggest: int = 26) -> list[tuple[int, int]]:
    """Centres of red round badges (the white digit inside is closed over)."""
    import cv2
    import numpy as np
    a = np.asarray(img.convert("RGB")).astype(int)
    m = ((a[..., 0] > 150) & (a[..., 0] - a[..., 1] > 90) & (a[..., 0] - a[..., 2] > 90)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    n, _, st, _ = cv2.connectedComponentsWithStats(m, 8)
    sx = img.width / 1280
    out = []
    for i in range(1, n):
        x, y, w, h, area = st[i]
        if 9 * sx <= w <= biggest * sx and 9 * sx <= h <= biggest * sx and 0.7 < w / h < 1.43 and area > fill * w * h:
            out.append((int(x + w / 2), int(y + h / 2)))
    return out


def label_of(dot, words, W: int) -> str | None:
    """The label under the badge's icon: up to 35 px left of it, 15-60 px below (normalised,
    two-word labels glued: "Hot" "Events" -> "hotevents")."""
    sx = W / 1280
    bx, by = dot
    near = sorted((w for w in words if bx - 40 * sx <= w.cx <= bx + 8 * sx and by + 12 * sx <= w.cy <= by + 62 * sx),
                  key=lambda w: (round(w.cy / (8 * sx)), w.cx))
    if not near:
        return None
    first = near[0]
    line = [w for w in near if abs(w.cy - first.cy) < 8 * sx]
    return _norm("".join(w.text for w in line)) or None


def found(img, words, min_x: int = 0) -> list[tuple[str, tuple[str, ...]]]:
    """[(label, tasks)] for every badge that sits over a labelled icon; tasks () = no task."""
    out = []
    for d in dots(img):
        if d[0] < min_x:
            continue
        lab = label_of(d, words, img.width)
        if not lab:
            continue
        key = next((k for k in sorted(LABELS, key=len, reverse=True) if k in lab), None)
        if key is None:
            continue
        out.append((LABELS[key], TASKS.get(key, ())))
    return out


def right_column(img, ocr) -> list[tuple[str, tuple[str, ...]]]:
    """The right icon column only (its small labels are read on a 3x crop: the whole frame's
    OCR misses them). `ocr(image) -> words`."""
    from peva.hands.verify import Word
    W, H = img.size
    x0 = int(0.925 * W)
    crop = img.crop((x0, 0, W, H))
    big = crop.resize((crop.width * 3, crop.height * 3))
    words = [Word(w.text, x0 + w.x / 3, w.y / 3, w.w / 3, w.h / 3) for w in ocr(big)]
    return found(img, words, min_x=x0)
