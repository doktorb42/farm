"""Tasks taught by a recording (Więcej ▾ → Nagrywanie): the bot repeats your clicks.

A recording (diagnostics/record_…) keeps, for every click, the game picture just
before it (step_NNN.png) and the place. Replaying a step:

  1. wait until the same piece of the screen (a patch around the recorded click)
     is visible again — searched near the recorded place, so a slightly moved
     button is still found;
  2. refuse the click if a forbidden word is next to it (Purchase, Buy, Use,
     Delete, Worth US$ …) — diamonds and paid things are never pressed;
  3. click / drag / turn the wheel like you did.

If a step's screen does not come back within a few seconds the replay stops
(nothing is clicked blindly) and the screen is saved for checking.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

PATCH_W, PATCH_H = 50, 34        # half size of the patch around a click (px @1280x720)
SEARCH = 220                     # how far from the recorded place the patch may have moved
MATCH_MIN = 0.80                 # template score that counts as "the same thing is there"
FLAT_STD = 9.0                   # a patch this plain (grass, a dark panel) proves nothing
WAIT_S = 10.0                    # per step: how long to wait for its screen
FORBIDDEN = ("purchase", "buy", "use", "delete", "detect", "contactsupport", "support", "worthus",
             "us$", "recharge", "topup", "pay")


def _norm(t: str) -> str:
    return re.sub(r"[^0-9a-z$]", "", (t or "").lower())


@dataclass
class Step:
    n: int
    t: float
    x: float
    y: float
    x1: float
    y1: float
    drag: bool
    wheel: int
    size: tuple
    near: list = field(default_factory=list)
    picture: Path | None = None
    anchor: tuple | None = None      # (word, dx, dy): the label you clicked on/next to, and where from its centre


def anchor_of(words, x: float, y: float, r: float = 45.0):
    """The word you clicked on (or right next to): a real label ("Claim", "Free", "Collect"),
    not a number (counters and timers change). (text, dx, dy) or None."""
    best = None
    for w in words or []:
        text, wx, wy, ww, wh = w[0], float(w[1]), float(w[2]), float(w[3]), float(w[4])
        t = _norm(text)
        if len(t) < 3 or not re.search(r"[a-z]{3}", t):
            continue
        cx, cy = wx + ww / 2, wy + wh / 2
        dx = max(wx - x, 0, x - (wx + ww))
        dy = max(wy - y, 0, y - (wy + wh))
        d = (dx * dx + dy * dy) ** 0.5
        if d <= r and (best is None or d < best[0]):
            best = (d, text, x - cx, y - cy)
    return (best[1], best[2], best[3]) if best else None


def find_anchor(words, anchor, x: float, y: float, kx: float = 1.0, ky: float = 1.0):
    """The anchor's label on the current screen (the copy nearest the recorded place):
    where to click, or None."""
    text, dx, dy = anchor
    key = _norm(text)
    hits = [w for w in words if _norm(w.text) == key
            or (len(key) >= 5 and _norm(w.text).startswith(key[:5]) and abs(len(_norm(w.text)) - len(key)) <= 2)]
    if not hits:
        return None
    w = min(hits, key=lambda w: (w.cx - x * kx) ** 2 + (w.cy - y * ky) ** 2)
    return w.cx + dx * kx, w.cy + dy * ky


def load_steps(folder: Path) -> list[Step]:
    folder = Path(folder)
    out = []
    try:
        lines = (folder / "steps.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for ln in lines:
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        pic = folder / f"step_{int(d['n']):03d}.png"
        words = d.get("words") if isinstance(d.get("words"), list) else []
        out.append(Step(int(d["n"]), float(d.get("t", 0)), float(d["x"]), float(d["y"]),
                        float(d.get("x1", d["x"])), float(d.get("y1", d["y"])), bool(d.get("drag")),
                        int(d.get("wheel") or 0), tuple(d.get("size") or (1280, 720)),
                        list(d.get("near") or []), pic if pic.exists() else None,
                        anchor_of(words, float(d["x"]), float(d["y"]))))
    return out


def forbidden(words) -> str | None:
    """The first forbidden word among `words` (texts or Word objects), or None."""
    for w in words:
        t = _norm(w if isinstance(w, str) else w.text)
        if not t:
            continue
        for f in FORBIDDEN:
            if (t.startswith(f) if len(f) <= 3 else f in t):
                return w if isinstance(w, str) else w.text
    return None


def check_recording(steps: list[Step]) -> list[str]:
    """Problems that make a recording unfit to be repeated (shown when adding it)."""
    probs = []
    if not steps:
        probs.append("brak kroków (steps.jsonl)")
    for s in steps:
        bad = forbidden(s.near)
        if bad:
            probs.append(f"krok {s.n}: obok kliknięcia jest „{bad}” — takich przycisków bot nie naciska")
        if s.picture is None and not s.wheel:
            probs.append(f"krok {s.n}: brak zrzutu step_{s.n:03d}.png")
    return probs


def _gray(img):
    import numpy as np
    return np.asarray(img.convert("L")).astype("float32")


def find_patch(recorded, current, x: float, y: float) -> tuple[float, float, float] | None:
    """Where the patch around (x, y) of the recorded picture is in the current
    picture (both scaled to the recorded size): (x, y, score), or None when the
    patch is too plain to prove anything."""
    import cv2
    import numpy as np
    W, H = recorded.size
    if current.size != recorded.size:
        current = current.resize(recorded.size)
    a, b = _gray(recorded), _gray(current)
    x0, y0 = int(max(0, x - PATCH_W)), int(max(0, y - PATCH_H))
    x1, y1 = int(min(W, x + PATCH_W)), int(min(H, y + PATCH_H))
    patch = a[y0:y1, x0:x1]
    if patch.size == 0 or float(patch.std()) < FLAT_STD:
        return None
    sx0, sy0 = max(0, x0 - SEARCH), max(0, y0 - SEARCH)
    sx1, sy1 = min(W, x1 + SEARCH), min(H, y1 + SEARCH)
    area = b[sy0:sy1, sx0:sx1]
    if area.shape[0] < patch.shape[0] or area.shape[1] < patch.shape[1]:
        return None
    res = cv2.matchTemplate(area, patch, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(res)
    if not np.isfinite(score):
        return None
    mx, my = sx0 + loc[0] + (x - x0), sy0 + loc[1] + (y - y0)
    return float(mx), float(my), float(score)


def same_screen(recorded, current) -> float:
    """0..1: how alike two whole pictures are (used for plain patches)."""
    import numpy as np
    a = np.asarray(recorded.convert("L").resize((64, 36))).astype(float)
    b = np.asarray(current.convert("L").resize((64, 36))).astype(float)
    return max(0.0, 1.0 - float(abs(a - b).mean()) / 60.0)


class Replayer:
    def __init__(self, routines, folder: Path, name: str = "") -> None:
        self.r = routines
        self.folder = Path(folder)
        self.name = name or self.folder.name
        self.steps = load_steps(self.folder)
        self.done = 0

    def where(self, step: Step):
        """Wait for the step's screen; returns (img, x, y) in the current picture's px, or None."""
        from PIL import Image
        r = self.r
        rec = Image.open(step.picture) if step.picture else None
        start = time.monotonic()
        end = start + WAIT_S
        best = 0.0
        tries = 0
        dismissed = False
        while time.monotonic() < end:
            img = r.frame()
            if img is None:
                return None
            if rec is None:
                return img, step.x * img.width / step.size[0], step.y * img.height / step.size[1]
            hit = find_patch(rec, img, step.x, step.y)
            kx, ky = img.width / rec.width, img.height / rec.height
            if hit is not None:
                best = max(best, hit[2])
                if hit[2] >= MATCH_MIN:
                    return img, hit[0] * kx, hit[1] * ky
            elif same_screen(rec, img) >= 0.85:
                return img, step.x * kx, step.y * ky
            tries += 1
            # the picture around the click is different (another reward, another icon...):
            # the label you clicked is enough, wherever it is now
            if step.anchor and tries % 2 == 0:
                spot = find_anchor(r.v.ocr_words(img), step.anchor, step.x, step.y, kx, ky)
                if spot is not None:
                    r.log.append(f"{self.name}: krok {step.n} po napisie „{step.anchor[0]}”")
                    return img, spot[0], spot[1]
            # something on top (a reward window): close it once, then look again
            if not dismissed and time.monotonic() - start > WAIT_S / 2 and hasattr(r, "_dismiss_rewards"):
                dismissed = True
                try:
                    r._dismiss_rewards()
                except Exception:  # noqa: BLE001 - only a helper
                    pass
            time.sleep(0.6)
        r.log.append(f"{self.name}: krok {step.n} — nie widzę tego ekranu (podobieństwo {best:.2f})")
        r.failure = (r.frame(), [], f"nagranie {self.name}, krok {step.n}")
        return None

    def run(self) -> int:
        r = self.r
        probs = check_recording(self.steps)
        if probs:
            r.log.append(f"{self.name}: nie powtarzam — " + "; ".join(probs[:2]))
            return 0
        if not r.to_base():
            r.log.append(f"{self.name}: nie wróciłam do bazy przed startem")
            return 0
        prev_t = None
        try:
            for s in self.steps:
                if prev_t is not None:
                    time.sleep(min(5.0, max(0.8, s.t - prev_t)))
                prev_t = s.t
                got = self.where(s)
                if got is None:
                    return self.done
                img, x, y = got
                near = [w for w in r.v.ocr_words(img) if abs(w.cx - x) < 70 and abs(w.cy - y) < 40]
                bad = forbidden(near)
                if bad:
                    r.log.append(f"{self.name}: krok {s.n} — obok jest „{bad}”, nie klikam")
                    r.failure = (img, near, f"nagranie {self.name}: zakazany przycisk")
                    return self.done
                kx, ky = img.width / s.size[0], img.height / s.size[1]
                if s.wheel:
                    ok = r.v.wheel_at(img, (x, y), s.wheel)
                elif s.drag:
                    ok = r.v.drag(img, (x, y), (x + (s.x1 - s.x) * kx, y + (s.y1 - s.y) * ky), steps=16, hold=0.3)
                else:
                    ok = r.v.click_tab(img, (x, y), lambda w, h: True)
                if not ok:
                    r.log.append(f"{self.name}: krok {s.n} przerwany (" + ("; ".join(r.v.log) or "?") + ")")
                    return self.done
                self.done += 1
            return self.done
        finally:
            time.sleep(1.0)
            r.to_base()
