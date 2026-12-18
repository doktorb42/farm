"""Troop training, as the operator showed it (recording 10.12 04:06, steps 101-108):

on the base a barracks done with its batch shows a round bubble (the unit's face) with a
green tick -> a tap collects the units, a second tap on the building opens its training
screen ("7958/17580" = units / room, the batch "155", "Duration", "Finish Now" | "Train").

The bot trains only up to a limit (operator: keep ~15k so that there is room to train for
points on Friday), the batch made smaller when the limit is near. Never "Finish Now"
(diamonds), never a speedup.
"""
from __future__ import annotations

import re
import time

from farm.heal import _norm

COUNTER = re.compile(r"(\d[\d,.]*)\s*/\s*(\d[\d,.]*)")
BACK = (0.009, 0.953)              # the training screen is full-screen: its back arrow bottom-left
NEUTRAL = (0.42, 0.57)             # the "units / room" line: a tap there only takes the typed number


def done_bubbles(img) -> list[tuple[float, float]]:
    """Barracks bubbles with the green tick (a batch is ready): their centres, by colour --
    any unit's face fits (a template of one face would not)."""
    import cv2
    import numpy as np
    a = np.asarray(img.convert("RGB")).astype(int)
    H, W = a.shape[:2]
    s = W / 1280
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    green = ((G > 170) & (R < 130) & (B < 160) & (G - R > 70)).astype(np.uint8)
    yellow = (R > 195) & (G > 130) & (G < 215) & (B < 115)          # the pin's ring
    n, _, stats, _ = cv2.connectedComponentsWithStats(green)
    out = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if not (45 * s * s <= area <= 130 * s * s and 9 * s <= w <= 30 * s and 6 * s <= h <= 22 * s):
            continue
        if y < 0.1 * H or y > 0.9 * H:
            continue
        ring = yellow[max(0, int(y - 30 * s)):int(y + 4 * s), max(0, int(x - 28 * s)):int(x + 4 * s)]
        if ring.size and ring.mean() > 0.02:
            out.append((float(x + w / 2 - 14 * s), float(y - 6 * s)))
    return out


IDLE_MIN = 0.78                    # train_idle.png: 0.84-0.97 on the operator's base, <= 0.82 elsewhere


def idle_bubbles(img) -> list[tuple[float, float]]:
    """Barracks with nothing to do: a white pin with a dark helmet and an arrow above the
    building (operator 11.12: "this means you can train"; recording 10.12 steps 103/106).
    A tap on the pin opens the training screen at once."""
    import cv2
    import numpy as np
    from farm.heal import TEMPLATES
    t = cv2.imread(str(TEMPLATES / "train_idle.png"))
    if t is None:
        return []
    W, H = img.size
    s = W / 1280
    if abs(s - 1) > 0.02:
        t = cv2.resize(t, (max(8, int(t.shape[1] * s)), max(8, int(t.shape[0] * s))))
    g = cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR)
    res = cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED)
    ys, xs = np.where(res >= IDLE_MIN)
    order = sorted(zip(res[ys, xs], xs, ys), reverse=True)
    out: list[tuple[float, float]] = []
    for _, x, y in order:
        cx, cy = x + t.shape[1] / 2, y + t.shape[0] / 2
        if not (0.1 * H < cy < 0.9 * H) or any(abs(cx - a) < 30 * s and abs(cy - b) < 30 * s for a, b in out):
            continue
        out.append((float(cx), float(cy)))
    return out


def to_int(t: str) -> int | None:
    d = re.sub(r"[^\d]", "", t or "")
    return int(d) if d else None


def counter(words, W, H) -> tuple[int, int] | None:
    """ "7958/17580" above the costs: (units, room)."""
    line = " ".join(w.text for w in sorted(words, key=lambda w: w.cx) if 0.5 * H < w.cy < 0.63 * H and w.cx < 0.55 * W)
    m = COUNTER.search(line)
    if not m:
        return None
    a, b = to_int(m.group(1)), to_int(m.group(2))
    return (a, b) if a is not None and b and a <= b else None


def batch(words, W, H):
    """The batch number right of the slider ("155"): (value, word) or None."""
    w = next((w for w in words if 0.68 * H < w.cy < 0.78 * H and w.cx > 0.57 * W
              and re.fullmatch(r"[\d,]+", w.text or "")), None)
    return (to_int(w.text), w) if w is not None else None


class Trainer:
    def __init__(self, routines, settings, weekday: int) -> None:
        self.r = routines
        self.limit = int(settings["train_limit"])
        self.friday_full = bool(settings["train_friday_full"])
        self.weekday = weekday                     # the game's day (Friday = 4)
        self.started: list[str] = []
        self.units = None

    def look(self):
        img = self.r.frame()
        return (img, self.r.v.ocr_words(img)) if img is not None else (None, [])

    def back(self) -> None:
        img = self.r.frame()
        if img is not None:
            self.r._click(img, (BACK[0] * img.width, BACK[1] * img.height), what="wstecz (szkolenie)")
            time.sleep(1.0)
        self.r.to_base()

    def one(self, spot, collect: bool = True) -> None:
        r = self.r
        img = r.frame()
        if collect:
            if img is None or not r._click(img, spot, what="koszary: odbiór gotowych"):
                return
            time.sleep(1.5)
            img = r.frame()
        if img is None or not r._click(img, spot, what="koszary: otwarcie" if collect else "koszary: wolne (pinezka)"):
            return
        time.sleep(2.0)
        img, words = self.look()
        if img is None:
            return
        W, H = img.size
        train = next((w for w in words if _norm(w.text).startswith("train") and w.cx > 0.5 * W and w.cy > 0.85 * H), None)
        cnt = counter(words, W, H)
        if train is None or cnt is None:
            # 12.12 13:21-19:29: four times "not the training screen" -- the graphics card reads too
            try:
                from farm import gpu_ocr
                more = gpu_ocr.words(img)
            except Exception:  # noqa: BLE001
                more = []
            words = words + more
            train = train or next((w for w in more if _norm(w.text).startswith("train") and w.cx > 0.5 * W
                                   and w.cy > 0.85 * H), None)
            cnt = cnt or counter(more, W, H)
        if train is None or cnt is None:
            r.log.append("szkolenie: nie widzę ekranu szkolenia (Train / liczba wojsk)")
            if r.failure is None:
                r.failure = (img, words, "szkolenie — ekran po pinezce")
            self.back()
            return
        units, room = cnt
        self.units = f"{units}/{room}"
        limit = room if (self.friday_full and self.weekday == 4) else min(self.limit, room)
        free = limit - units
        if free <= 0:
            r.log.append(f"szkolenie: {units}/{room} — limit {limit} osiągnięty, nie szkolę")
            self.back()
            return
        b = batch(words, W, H)
        if b is None or b[0] is None:
            r.log.append("szkolenie: nie odczytałam liczby w partii")
            self.back()
            return
        n, box = b
        if n > free:                                 # a smaller batch: up to the limit only
            if not r.v.type_into(img, (box.cx, box.cy), str(free)):
                r.log.append("szkolenie: wpisywanie liczby przerwane")
                self.back()
                return
            time.sleep(0.4)
            r._click(img, (NEUTRAL[0] * W, NEUTRAL[1] * H), what="szkolenie (zatwierdzenie liczby)")
            time.sleep(0.8)
            img, words = self.look()
            b2 = batch(words, W, H) if img is not None else None
            if b2 is None or b2[0] is None or b2[0] > free:
                r.log.append(f"szkolenie: liczba w partii nie zmieniła się na {free} — nie szkolę")
                self.back()
                return
            n = b2[0]
            train = next((w for w in words if _norm(w.text) == "train" and w.cx > 0.5 * W and w.cy > 0.85 * H), train)
        if any(_norm(w.text).startswith(("finish", "speed")) and abs(w.cx - train.cx) < 0.06 * W
               and abs(w.cy - train.cy) < 0.05 * H for w in words):
            r.log.append("szkolenie: przy „Train” widzę „Finish/Speed” — nie klikam")
            self.back()
            return
        if r._click(img, (train.cx, train.cy), what="Train"):
            time.sleep(1.5)
            _, words = self.look()
            if any(_norm(w.text).startswith(("training", "speed")) for w in words):
                self.started.append(str(n))
                self.units = f"{units + n}/{room}"
        self.back()

    def run(self) -> str:
        r = self.r
        from peva.hands.bounty import to_home_base
        if not r.to_base() or not to_home_base(r):     # the barracks are in the base, not on the map
            return "szkolenie: nie wróciłam do bazy"
        img = r.frame()
        if img is None or r.scene() != "BAZA":
            return "szkolenie: nie widzę bazy"
        done = done_bubbles(img)
        idle = [p for p in idle_bubbles(img) if not any(abs(p[0] - a) < 40 and abs(p[1] - b) < 60 for a, b in done)]
        jobs = [(p, True) for p in done] + [(p, False) for p in idle]
        if not jobs:
            return "szkolenie: wszystkie koszary szkolą (brak ✓ i wolnych)"
        for spot, collect in jobs[:4]:
            try:
                self.one(spot, collect)
            except Exception as exc:  # noqa: BLE001
                r.log.append(f"szkolenie: {type(exc).__name__}")
                r.to_base()
        return ("szkolenie: rozpoczęte partie " + " + ".join(self.started) if self.started else "szkolenie: nic nie rozpoczęte") \
            + (f" | wojsko {self.units} (limit {self.limit})" if self.units else "")
