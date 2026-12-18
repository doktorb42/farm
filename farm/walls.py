"""City Walls: repaired for diamonds before the base burns and is moved (operator 15.12).

Every hit on the base takes durability off the walls; at zero the base burns and is
moved to a random place. The walls restore by themselves, slowly. The operator's
rule: a repair only below 30 % durability, at most 200 diamonds a day (one repair:
50 diamonds = 12,600 durability). This is the ONLY place where the bot spends diamonds,
and only after the game's own question reads "Spend 50 Diamonds to restore ... City
Wall Durability?".

From the operator's recording diagnostics/record_20261215_153408 (1280x720): the base ->
the city gate (346, 573) -> "Lv.26 City Walls" with Details / Upgrade / Defense ->
Defense (399, 630) -> "City Walls" panel: "26,525/50,400" over the yellow "Repair"
(642, 623) -> "Tips": "Spend 50 Diamonds to restore 12,600 City Wall Durability?" ->
Confirm (664, 420) -> the round back arrow (504, 685).
"""
from __future__ import annotations

import re
import time
from pathlib import Path

from peva.hands.verify import _norm

GATE = (0.270, 0.796)             # the city gate in the base view as recorded (fallback)
DEFENSE_FROM_GATE = (53, 57)      # its popup's "Defense" button, from the tap on the gate (px @1280)
REPAIR = (0.502, 0.865)
BACK = (0.394, 0.951)
BELOW = 0.30                      # repair only below this share of durability
COST = 50                         # diamonds a repair (the Tips text must say so)
RESTORE = 12_600                  # durability a repair gives
AGAIN_S = 330                     # the next repair only after 5 min (operator 15.12): a look again then
DAY_CAP = 200                     # diamonds a day at most
DURABILITY = re.compile(r"(\d[\d,.]{2,})\s*/\s*(\d[\d,.]{2,})")
SPEND = re.compile(r"spend\s*(\d+)\s*diamond", re.I)


def durability(text: str) -> tuple[int, int] | None:
    """ "26,525/50,400" -> (26525, 50400). Of several reads the HIGHEST: a misread cuts digits
    off ("525/50,400" under the icon, 15.12 recording), it never adds any -- a low misread
    would spend diamonds for nothing."""
    best = None
    for m in DURABILITY.finditer(text or ""):
        a, b = (int(re.sub(r"[,.]", "", g)) for g in m.groups())
        if 0 <= a <= b and b >= 1000 and (best is None or a > best[0]):
            best = (a, b)
    return best


def bar_texts(words) -> list[str]:
    """The durability bar's number as one string: OCR splits "41,300/50,400" into "41",
    "300/50", "400" (15.12 16:07). Only words on the same line and touching each other
    (gap under 12 px) are joined -- never a number from beside the bar."""
    out = []
    seen, uniq = set(), []
    for w in words:                                  # two readers / two passes: each word once
        k = (w.text, round(w.x / 4), round(w.cy / 4))
        if k not in seen:
            seen.add(k)
            uniq.append(w)
    words = uniq
    for w in words:
        if "/" not in (w.text or "") or not any(ch.isdigit() for ch in w.text):
            continue
        line = sorted((o for o in words if abs(o.cy - w.cy) < 5), key=lambda o: o.x)
        i = line.index(w)
        lo = i
        while lo > 0 and line[lo].x - (line[lo - 1].x + line[lo - 1].w) < 12 and \
                re.fullmatch(r"[\d,.]+", line[lo - 1].text or ""):
            lo -= 1
        hi = i
        while hi + 1 < len(line) and line[hi + 1].x - (line[hi].x + line[hi].w) < 12 and \
                re.fullmatch(r"[\d,.]+", line[hi + 1].text or ""):
            hi += 1
        out.append("".join(o.text for o in line[lo:hi + 1]))
    return out


def repair_price(text: str) -> int | None:
    """The Tips question: "Spend 50 Diamonds to restore 12,600 City Wall Durability?" -> 50;
    anything else (no "City Wall" in it) -> None."""
    t = (text or "").replace("\n", " ")
    if "wall" not in t.lower() or "durab" not in t.lower():
        return None
    m = SPEND.search(t.replace(" ", " "))
    return int(m.group(1)) if m else None


def gate_spot(img):
    """The city gate by its picture (the base view may sit a bit off), else as recorded."""
    try:
        import cv2
        import numpy as np
        from PIL import Image
        tpl = np.asarray(Image.open(Path(__file__).resolve().parents[1] / "peva" / "hands" / "templates"
                                    / "city_walls.png").convert("L"))
        W, H = img.size
        sx = W / 1280
        if abs(sx - 1) > 0.02:
            tpl = cv2.resize(tpl, (round(tpl.shape[1] * sx), round(tpl.shape[0] * sx)))
        g = np.asarray(img.convert("L"))
        res = cv2.matchTemplate(g, tpl, cv2.TM_CCOEFF_NORMED)
        _, best, _, at = cv2.minMaxLoc(res)
        if best >= 0.7:
            return at[0] + tpl.shape[1] / 2, at[1] + tpl.shape[0] / 2
    except Exception:  # noqa: BLE001
        pass
    return GATE[0] * img.width, GATE[1] * img.height


class Walls:
    def __init__(self, routines, spent_today: int) -> None:
        self.r = routines
        self.spent = int(spent_today or 0)
        self.again = False                # repaired and still low: the app looks again in AGAIN_S

    def _look(self):
        from farm.freebies import Freebies
        img = self.r.frame()
        return (img, self.r.v.ocr_words(img) + Freebies.gpu(img)) if img is not None else (None, [])

    def _text(self, words) -> str:
        return " ".join(w.text for w in sorted(words, key=lambda w: (round(w.cy / 8), w.cx)))

    def run(self) -> str:
        r = self.r
        from peva.hands.bounty import to_home_base
        if not r.to_base() or not to_home_base(r):
            return "ściana: nie weszłam do bazy"
        try:
            img = r.frame()
            if img is None:
                return "ściana: brak obrazu"
            gx, gy = gate_spot(img)
            r._click(img, (gx, gy), what="City Walls")
            time.sleep(1.2)
            img, words = self._look()
            # 16.12 (season 2): OCR read only "Lv.26CityV" of "Lv.26 City Walls"
            if img is None or not any("wall" in _norm(w.text) or "cityw" in _norm(w.text)
                                      or "cityv" in _norm(w.text) for w in words):
                r.failure = (img, words, "ściana — okienko bramy")
                return "ściana: po kliknięciu bramy nie widzę „City Walls”"
            dfn = next((w for w in words if _norm(w.text).startswith("defen")), None)
            sx = img.width / 1280
            spot = (dfn.cx, dfn.cy - 0.02 * img.height) if dfn else \
                (gx + DEFENSE_FROM_GATE[0] * sx, gy + DEFENSE_FROM_GATE[1] * sx)
            r._click(img, spot, what="Defense (ściana)")
            time.sleep(1.5)
            for _ in range(1):            # one repair a visit: the next one only after 5 min
                img, words = self._look()
                if img is None:
                    break
                time.sleep(0.6)
                _, words2 = self._look()                     # a second frame: the higher read counts
                d = durability(" ".join(bar_texts(words) + bar_texts(words2)) + " "
                               + self._text(words) + " " + self._text(words2))
                if d is None:
                    r.failure = (img, words, "ściana — wytrzymałość")
                    return "ściana: nie odczytałam wytrzymałości"
                now, full = d
                share = now / full
                if share >= BELOW:
                    return f"ściana: {now:,}/{full:,} ({share:.0%}) — bez naprawy".replace(",", " ")
                if self.spent + COST > DAY_CAP:
                    return (f"ściana: {now:,}/{full:,} ({share:.0%}) — dzisiejszy limit {DAY_CAP} diamentów "
                            "wydany, nie naprawiam").replace(",", " ")
                r._click(img, (REPAIR[0] * img.width, REPAIR[1] * img.height), what="Repair (ściana)")
                time.sleep(1.2)
                img, words = self._look()
                price = repair_price(self._text(words)) if img is not None else None
                ok = next((w for w in words if _norm(w.text).startswith("confirm")), None)
                if price is None or price > COST or ok is None:
                    r.log.append(f"ściana: pytanie o naprawę nie takie, jak trzeba (cena {price}) — Cancel")
                    if img is not None:
                        from peva.hands.recover import popup_close
                        x = popup_close(img)
                        if x is not None:
                            r._click(img, x, what="zamknięcie pytania")
                    return "ściana: nie naprawiona (nie rozpoznałam pytania o cenę)"
                if not r._click(img, (ok.cx, ok.cy), what=f"Confirm (naprawa ściany za {price} diamentów)"):
                    return "ściana: kliknięcie Confirm przerwane"
                self.spent += price
                after = (now + RESTORE) / full
                self.again = after < BELOW and self.spent + COST <= DAY_CAP
                time.sleep(1.5)
                return (f"ściana: naprawa za {price} diamentów → ok. {after:.0%} (dziś {self.spent}/{DAY_CAP})"
                        + (f"; następna za {AGAIN_S // 60} min" if self.again else ""))
            return "ściana: nic do zrobienia"
        finally:
            img = r.frame()
            if img is not None and r.scene() not in ("BAZA", "MAPA"):
                r._click(img, (BACK[0] * img.width, BACK[1] * img.height), what="wyjście (ściana)")
                time.sleep(1.0)
            r.to_base()
