"""Leveled resource chests before the main plunders the farm (operator 15.12).

The main takes 12M a hit and 400M a day, in proportion to what lies in the base
(Zent at most 10M a day). The farm keeps most of its food and wood in Leveled
Chests (warehouse -> Resources); the chests grow with the farm's HQ level, so they
are kept until they are needed:

  - only after "Main łupi" (the operator's button): the top bar is read and only the
    food / wood missing up to the target is opened;
  - Purple and Blue (and plain) Food / Wood Leveled Chests only -- never the Orange
    ("gold") ones (kept until the main is near HQ 30), never Zent or anything else;
  - the popup's own text says how much one chest gives ("154.8K Wood can be obtained
    at the current headquarters level"); the number of chests is typed in its field and
    read back before "Use".

From the operator's recording diagnostics/record_20261215_152844 (1280x720):
Warehouse (1255, 626) -> Resources tab (699, 60) -> a chest -> its popup: the number
field right of the slider, "Use" under it -> "Congratulations!" (closed by a tap).
"""
from __future__ import annotations

import math
import re
import time

from peva.hands.verify import _norm

WAREHOUSE = (0.980, 0.872)        # the right column's "Warehouse"
RESOURCES_TAB = (0.546, 0.083)    # the warehouse's "Resources" tab
# the chest grid with no chest selected: four columns, the first two rows hold the
# food / wood / Zent Leveled Chests (record 15.12: orange, purple, blue food; orange,
# purple, blue wood; purple, blue Zent)
COLS = (0.408, 0.469, 0.530, 0.591)
ROWS = (0.174, 0.282)
FIELD_FROM_USE = (103, -54)       # the number field, from the "Use" label (px @1280)
ROW2_UNDER_USE = 80               # a first-row chest's popup pushes the second row under it:
                                  # 15.12 "Use" at y 318 -> the second row at y 398 (px @1280)
WAREHOUSE_BACK = (0.392, 0.950)
MAX_CHESTS = 5000                 # one "Use" never opens more than this
AMOUNT = re.compile(r"(\d+(?:[.,]\d+)?)\s*([KMGB])?\s*(food|wood)", re.I)


def chest_kind(title: str) -> tuple[str | None, str | None]:
    """ "Blue Food Leveled Chest" -> ("Food", "blue"); anything not a food / wood Leveled
    Chest -> (None, None)."""
    t = _norm(title)
    if "leveled" not in t and "levelled" not in t:
        return None, None
    kind = "Food" if "food" in t else "Wood" if "wood" in t else None
    tier = next((c for c in ("orange", "purple", "blue") if c in t), "plain")
    return kind, tier


def per_chest(text: str) -> float | None:
    """ "154.8K Wood can be obtained ..." -> 154800."""
    m = AMOUNT.search((text or "").replace(" ", " "))
    if not m:
        return None
    mult = {"k": 1e3, "m": 1e6, "g": 1e9, "b": 1e9}.get((m.group(2) or "").lower(), 1)
    return float(m.group(1).replace(",", ".")) * mult


def missing(stock: dict, target: float) -> dict:
    """How much food / wood is missing in the base up to `target` each."""
    return {k: max(0.0, target - float(stock.get(k, 0))) for k in ("Food", "Wood")}


def how_many(need: float, per: float) -> int:
    if need <= 0 or per <= 0:
        return 0
    return min(MAX_CHESTS, math.ceil(need / per))


class Chests:
    def __init__(self, routines, target: float) -> None:
        self.r = routines
        self.target = target
        self.opened: dict[str, float] = {"Food": 0.0, "Wood": 0.0}

    def _look(self):
        from farm.freebies import Freebies
        img = self.r.frame()
        if img is None:
            return None, []
        return img, self.r.v.ocr_words(img) + Freebies.gpu(img)

    def _rel(self, img, rel, what: str) -> bool:
        return self.r._click(img, (rel[0] * img.width, rel[1] * img.height), what=what)

    def _popup(self, words, H):
        """The open chest popup: (title, its words, the "Use" word) or None."""
        lev = [w for w in words if "leveled" in _norm(w.text) or "levelled" in _norm(w.text)]
        use = [w for w in words if _norm(w.text) == "use"]
        if not lev or len(use) != 1:
            return None
        t = lev[0]
        title = " ".join(w.text for w in sorted(words, key=lambda w: w.cx) if abs(w.cy - t.cy) < 0.5 * max(8, t.h))
        body = " ".join(w.text for w in sorted(words, key=lambda w: (round(w.cy / 8), w.cx))
                        if t.cy < w.cy < use[0].cy)
        return title, body, use[0]

    def _field_value(self, img, use) -> int | None:
        sx = img.width / 1280
        fx, fy = use.cx + FIELD_FROM_USE[0] * sx, use.cy + FIELD_FROM_USE[1] * sx
        box = (int(fx - 30 * sx), int(fy - 12 * sx), int(fx + 30 * sx), int(fy + 12 * sx))
        crop = img.crop(box).resize(((box[2] - box[0]) * 3, (box[3] - box[1]) * 3))
        text = " ".join(w.text for w in self.r.v.ocr_words(crop))
        try:
            from farm import gpu_ocr
            text += " " + " ".join(t for t, _ in gpu_ocr.lines(crop))
        except Exception:  # noqa: BLE001
            pass
        nums = [int(x.replace(",", "")) for x in re.findall(r"\d[\d,]*", text)]
        return max(nums) if nums else None

    def run(self, stock: dict) -> str:
        r = self.r
        need = missing(stock, self.target)
        if not any(need.values()):
            return (f"skrzynie: w bazie jest dość (jedzenie {stock.get('Food', 0) / 1e6:.0f}M, "
                    f"drewno {stock.get('Wood', 0) / 1e6:.0f}M; cel {self.target / 1e6:.0f}M) — nic nie otwieram")
        if not r.to_base():
            return "skrzynie: nie wróciłam do bazy"
        img = r.frame()
        if img is None or not self._rel(img, WAREHOUSE, "Warehouse"):
            return "skrzynie: nie otworzyłam magazynu"
        time.sleep(1.5)
        img = r.frame()
        if img is not None:
            self._rel(img, RESOURCES_TAB, "Resources")
            time.sleep(1.0)
        try:
            for row in ROWS:
                for col in COLS:
                    if not any(v > 0 for v in need.values()):
                        break
                    img = r.frame()
                    if img is None:
                        break
                    spot = (col * img.width, row * img.height)
                    if row == ROWS[1]:
                        _, w0 = self._look()
                        open_ = self._popup(w0, img.height)
                        if open_ is not None and open_[2].cy < (ROWS[1] + 0.12) * img.height:
                            # a first-row chest's popup is open: the second row sits under it
                            spot = (spot[0], open_[2].cy + ROW2_UNDER_USE * img.width / 1280)
                    r._click(img, spot, what="skrzynia")
                    time.sleep(1.0)
                    img, words = self._look()
                    pop = self._popup(words, img.height) if img is not None else None
                    if pop is None:
                        continue
                    title, body, use = pop
                    kind, tier = chest_kind(title)
                    if kind is None or tier == "orange" or need.get(kind, 0) <= 0:
                        continue                                    # Zent, the gold chests, enough of it
                    per = per_chest(body) or per_chest(title + " " + body)
                    if not per:
                        r.log.append(f"skrzynie: „{title}” — nie odczytałam, ile daje; pomijam")
                        continue
                    n = how_many(need[kind], per)
                    sx = img.width / 1280
                    field = (use.cx + FIELD_FROM_USE[0] * sx, use.cy + FIELD_FROM_USE[1] * sx)
                    if n > 1:
                        if not r.v.type_into(img, field, str(n)):
                            r.log.append("skrzynie: wpisywanie liczby przerwane")
                            return self._summary()
                        time.sleep(0.4)
                        r._click(img, (use.cx, use.cy - 0.17 * img.height), what="skrzynie (zatwierdzenie liczby)")
                        time.sleep(0.8)
                        img, words = self._look()
                        pop2 = self._popup(words, img.height) if img is not None else None
                        if pop2 is None or chest_kind(pop2[0]) != (kind, tier):
                            r.log.append("skrzynie: po wpisaniu liczby okienko się zmieniło — nie otwieram")
                            continue
                        use = pop2[2]
                    got = self._field_value(img, use)
                    if got is None or got < 1 or got > n:
                        r.log.append(f"skrzynie: w polu jest {got}, a chciałam {n} — nie otwieram")
                        continue
                    if not r._click(img, (use.cx, use.cy), what=f"Use ({got}× {title})"):
                        return self._summary()
                    time.sleep(1.5)
                    r._dismiss_rewards()
                    need[kind] -= got * per
                    self.opened[kind] += got * per
                    r.log.append(f"skrzynie: {got}× {title} → +{got * per / 1e6:.1f}M")
            return self._summary(need)
        finally:
            img = r.frame()
            if img is not None and r.scene() not in ("BAZA", "MAPA"):
                self._rel(img, WAREHOUSE_BACK, "wyjście z magazynu")
                time.sleep(1.0)
            r.to_base()

    def _summary(self, need: dict | None = None) -> str:
        got = ", ".join(f"{'jedzenie' if k == 'Food' else 'drewno'} +{v / 1e6:.0f}M"
                        for k, v in self.opened.items() if v)
        left = ""
        if need and any(v > 0 for v in need.values()):
            left = " | brakuje jeszcze: " + ", ".join(
                f"{'jedzenie' if k == 'Food' else 'drewno'} {v / 1e6:.0f}M" for k, v in need.items() if v > 0) + \
                " (pomarańczowe zostają)"
        return "skrzynie: " + (got or "nic nie otwarte") + left
