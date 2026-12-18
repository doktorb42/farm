"""Healing the wounded (record_20261209_020701) and the radar's Claim All
(record_20261209_020142), both taught by the operator's recordings.

Healing: the bandage icon (left column of the base/map) opens the Hospital. Each
kind of troop has a slider (all at max at first). The bot slides them down
together, a bit at a time, until the time on the blue "Heal" button is at most
one hour, then presses Heal. The next hour it comes back for the rest, until no
one is wounded. Never "Finish Now" (diamonds) -- that orange button is left of
Heal and is never clicked.

Radar: the satellite dish icon -> "Claim All" at the bottom, until it is gone.
The ad above it ("Massive Resource Supplies ... Worth US$") is never touched.
"""
from __future__ import annotations

import re
import time
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parent.parent / "peva" / "hands" / "templates"
COUNT_X = (0.562, 0.615)          # the number box right of each slider (x share of the width)
EMPTY_SPOT = (0.5, 0.68)           # the empty lower part of the Hospital list
SLIDER_X = (559, 700)            # handle centre at 0 / at max (px @1280)
PANEL_X = (545, 716)             # where the handles are
MAX_HEAL_S = 3600                # the operator: at most one hour per heal
MIN_HEAL_S = int(0.75 * MAX_HEAL_S)   # a heal much shorter than that wastes the hour: slide up
# Heal button time / Duration, seen twice on 09.12 (01:06:34 / 02:46:24 and 01:01:27 / 02:33:36):
# 0.400 both times (the account's healing buffs). Used until the button's own time is read.
HEAL_RATIO = 0.40


def _norm(t: str) -> str:
    return re.sub(r"[^0-9a-z]", "", (t or "").lower())


@__import__("functools").lru_cache(maxsize=32)
def _template(name: str):
    import cv2
    return cv2.imread(str(TEMPLATES / name))


def find_icon(img, name: str, min_score: float = 0.6, red: bool = False, orange: bool = False):
    """A left-column icon (hospital_icon.png / radar_icon.png): its centre, or None."""
    import cv2
    import numpy as np
    tpl = _template(name)
    if tpl is None:
        return None
    W, H = img.size
    s = W / 1280
    frame = cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR)
    area = frame[int(0.35 * H):int(0.95 * H), :int(0.14 * W)]
    best = None
    for k in (0.9, 1.0, 1.1):
        t = cv2.resize(tpl, (max(8, int(tpl.shape[1] * s * k)), max(8, int(tpl.shape[0] * s * k))))
        if t.shape[0] >= area.shape[0] or t.shape[1] >= area.shape[1]:
            continue
        res = cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(res)
        if best is None or mx > best[0]:
            best = (mx, loc[0] + t.shape[1] / 2, int(0.35 * H) + loc[1] + t.shape[0] / 2, t.shape)
    if best is None or best[0] < min_score:
        return None
    _, cx, cy, shape = best
    p = frame[int(cy - shape[0] / 2):int(cy + shape[0] / 2), int(cx - shape[1] / 2):int(cx + shape[1] / 2)]
    p = p.reshape(-1, 3).astype(int)                # (BGR)
    if red:                                     # the hospital's red cross must be there
        if not p.size or ((p[:, 2] > 170) & (p[:, 1] < 80) & (p[:, 0] < 80)).mean() < 0.03:
            return None
    if orange:                                  # the nurse's orange visor
        if not p.size or ((p[:, 2] > 200) & (p[:, 1] > 90) & (p[:, 1] < 190) & (p[:, 0] < 90)).mean() < 0.05:
            return None
    return float(cx), float(cy)


def slider_handles(img) -> list[tuple[float, float]]:
    """The blue slider handles in the Hospital list, top to bottom: (x, y) centres."""
    import numpy as np
    W, H = img.size
    s = W / 1280
    a = np.asarray(img.convert("RGB")).astype(int)
    x0, x1 = int(PANEL_X[0] * s), int(PANEL_X[1] * s)
    rows = []
    for y in range(int(0.28 * H), int(0.78 * H)):
        line = a[y, x0:x1]
        blue = (line[:, 2] > 120) & (line[:, 0] < 95) & (line[:, 2] - line[:, 0] > 50)
        xs = np.where(blue)[0]
        if len(xs) < 3 or not 10 * s <= xs.max() - xs.min() <= 24 * s:
            continue                                  # not a handle (its blue frame around white bars)
        rows.append((y, x0 + (xs.min() + xs.max()) / 2))
    out: list[tuple[float, float]] = []
    group: list = []
    for y, x in rows + [(10 ** 9, 0)]:
        if group and y - group[-1][0] > 3:
            if len(group) >= 12 * s:                  # a handle is ~30 px high
                ys = [g[0] for g in group]
                xs = sorted(g[1] for g in group)
                out.append((xs[len(xs) // 2], (min(ys) + max(ys)) / 2))
            group = []
        group.append((y, x))
    return out


def parse_time(text: str, hm: bool = False) -> int | None:
    m = re.search(r"(\d{1,2})\s*[:;.]\s*(\d{2})\s*[:;.]\s*(\d{2})", text or "")
    if m:
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
    if hm:                                 # "Duration: 02:46:" (the seconds cut off): hh:mm
        m = re.search(r"(\d{1,2})\s*[:;.]\s*(\d{2})", text or "")
        if m:
            return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + 59
    return None


def white_text(crop):
    """White letters on a coloured button -> black on white (Windows OCR reads that far better)."""
    import numpy as np
    from PIL import Image
    a = np.asarray(crop.convert("RGB")).astype(int)
    m = a.min(axis=2) > 190
    return Image.fromarray(np.where(m, 0, 255).astype("uint8")).convert("RGB")


def fmt(s: int | None) -> str:
    if s is None:
        return "?"
    return f"{s // 3600:d}:{s % 3600 // 60:02d}:{s % 60:02d}"


class Healer:
    def __init__(self, routines, state=None) -> None:
        self.r = routines
        self.state = state                       # EventState: the Heal/Duration ratio is kept there
        self.injured = None
        self.collected = 0
        self.helped = 0
        self.left = None                         # s till the running heal ends (the next look then)

    def _box(self, img, box, scale: int = 2):
        from peva.hands.verify import Word
        x0, y0, x1, y1 = (int(v) for v in box)
        crop = img.crop((x0, y0, x1, y1)).resize(((x1 - x0) * scale, (y1 - y0) * scale))
        return [Word(w.text, x0 + w.x / scale, y0 + w.y / scale, w.w / scale, w.h / scale)
                for w in self.r.v.ocr_words(crop)]

    def _read(self, img, box, scale: int, white: bool) -> str:
        x0, y0, x1, y1 = (int(v) for v in box)
        crop = img.crop((x0, y0, x1, y1))
        if white:
            crop = white_text(crop)
        crop = crop.resize(((x1 - x0) * scale, (y1 - y0) * scale))
        words = self.r.v.ocr_words(crop)
        if not words:
            # Windows OCR now and then returns nothing (busy with the eyes' read): once more
            time.sleep(0.4)
            words = self.r.v.ocr_words(crop)
        return " ".join(w.text for w in words)

    def button_time(self, img) -> int | None:
        """The time on the blue Heal button ("01:06:34" under "Heal") -- the real one (operator).
        White on blue: read as it is and as black-on-white, the time line and the whole button."""
        W, H = img.size
        # the card first: it reads this white-on-blue button every time (10.12 tests)
        from farm import gpu_ocr
        crop = img.crop((int(0.54 * W), int(0.84 * H), int(0.63 * W), int(0.91 * H)))
        t = parse_time(" ".join(text for text, _ in gpu_ocr.lines(crop)))
        if t is not None:
            return t
        # first the digits alone -- right of the clock icon, under "Heal" (10.12: with the
        # icon and the half-cut "Heal" in the crop the time was not read; alone: every time)
        # (Windows OCR wants room around the text: the tight crop also with a white margin)
        from PIL import Image
        x0, y0, x1, y1 = (int(v) for v in (0.574 * W, 0.872 * H, 0.618 * W, 0.902 * H))
        for sc in (3, 4, 2):
            crop = white_text(img.crop((x0, y0, x1, y1)))
            pad = Image.new("RGB", (crop.width + 40, crop.height + 30), "white")
            pad.paste(crop, (20, 15))
            pad = pad.resize((pad.width * sc, pad.height * sc))
            t = parse_time(" ".join(w.text for w in self.r.v.ocr_words(pad)))
            if t is not None:
                return t
        for box in ((0.574 * W, 0.872 * H, 0.618 * W, 0.902 * H),
                    (0.55 * W, 0.865 * H, 0.625 * W, 0.905 * H), (0.54 * W, 0.84 * H, 0.63 * W, 0.91 * H)):
            for white in (False, True):
                for sc in (2, 3, 1):
                    t = parse_time(self._read(img, box, sc, white))
                    if t is not None:
                        return t
        return None

    def duration(self, img) -> int | None:
        """"Duration: 02:46:24" above the buttons -- longer than the button's time."""
        W, H = img.size
        for sc in (2, 3):
            t = parse_time(self._read(img, (0.52 * W, 0.8 * H, 0.63 * W, 0.84 * H), sc, False), hm=True)
            if t is not None:
                return t
        return None

    def page_duration(self, img, words) -> int | None:
        """From the whole-screen read (it does see "Duration: 02:46:"): the time beside "ration"."""
        H = img.height
        dur = [w for w in words if "ration" in _norm(w.text)]
        if not dur:
            return None
        d = dur[0]
        line = " ".join(w.text for w in sorted(words, key=lambda w: w.cx)
                        if abs(w.cy - d.cy) < 0.015 * H and w.cx >= d.cx)
        return parse_time(line, hm=True)

    def heal_time(self, img, words=None) -> int | None:
        """The Heal button's time. Not read: Duration x the ratio seen before between the two
        (+5 %), or Duration itself (longer, so the heal comes out shorter -- never over 1 h)."""
        t = self.button_time(img)
        d = None
        if self.state is not None:
            d = self.duration(img)
            if t is not None and d and t > d:
                t = None                      # a misread: the button's time is never over Duration
            if t is not None and d:
                self.state.d["heal_ratio"] = round(t / d, 3)
                self.state.save()
        if t is not None:
            return t
        d = d if d is not None else self.duration(img)
        if d is None:
            if words is None:
                words = self.r.v.ocr_words(img)
            d = self.page_duration(img, words)
        if d is None:
            return None
        ratio = (self.state.d.get("heal_ratio") if self.state is not None else None) or HEAL_RATIO
        est = int(d * min(1.0, ratio * 1.03))
        self.r.log.append(f"leczenie: czasu na Heal nie odczytałam — liczę z Duration {fmt(d)} → ~{fmt(est)}")
        return est

    def open(self):
        """The left-column icon -> the Hospital. Two looks of that icon: the bandage (wounded
        waiting) and the nurse with the orange visor -- healed troops to collect (operator
        09.12: "jak to widzi to powinna odebrać i zacząć nowe leczenie"). The "8%" under
        both is how full the hospital is, not how far a heal got."""
        r = self.r
        if not r.to_base():
            r.log.append("leczenie: nie wróciłam do bazy")
            return None
        went_map = False
        tapped_collect = False
        for attempt in range(4):
            img = r.frame()
            if img is None:
                return None
            if self.ask_help(img):                     # healing runs, the alliance not asked yet
                continue
            spot = find_icon(img, "hospital_icon.png", red=True)
            if spot is None:
                # 12.12: the hospital's icon became a soldier in a white helmet with a headset and
                # "13%" under it (operator: "it stopped healing, the icon must have changed")
                spot = find_icon(img, "hospital_icon2.png", 0.72)
            nurse = None if spot is not None else find_icon(img, "helmet_icon.png", 0.7, orange=True)
            if spot is None and nurse is None:
                if not went_map and r.scene() == "BAZA":
                    from peva.hands.routines import Gatherer
                    Gatherer(r).to_map()                # (recorded on the map)
                    went_map = True
                    continue
                return None
            r._click(img, spot or nurse, what="szpital (ikona bandaża)" if spot else "ikona pielęgniarki (wyleczeni)")
            time.sleep(1.8)
            img = r.frame()
            words = r.v.ocr_words(img) if img is not None else []
            if any(_norm(w.text).startswith("hospital") for w in words) or \
                    any(_norm(w.text).startswith(("injured", "healing")) for w in words):
                return img, words
            if nurse is not None or not tapped_collect:
                # no Hospital window: the tap collected the healed troops -- then the icon again.
                # 12.12: the icon blinks between the bandage ("13%" = the hospital's fill) and a
                # soldier in a white helmet (healed troops ready): a tap on the soldier collects,
                # the next tap on the bandage opens the Hospital (11:05-20:12: six "no hospital")
                tapped_collect = True
                if any(_norm(w.text).startswith(("purchase", "buy", "worth", "finish")) for w in words):
                    r.log.append("leczenie: po ikonie pielęgniarki widzę płatny przycisk — nic nie klikam")
                    return None
                self.collected += 1
                r.log.append("leczenie: odebrane wyleczone wojska")
                r._dismiss_rewards()
                time.sleep(1.0)
                continue
            r.log.append("leczenie: po kliknięciu ikony nie widzę szpitala")
            r.failure = (img, words, "szpital")
            return None
        return None

    def ask_help(self, img) -> bool:
        """The bandage with a handshake (healing runs): one more tap asks the alliance to help
        (operator 09.12). If a window opens instead, its own "Help" button -- never Speed Up."""
        r = self.r
        spot = find_icon(img, "heal_help_icon.png", 0.75)
        if spot is None:
            return False
        r._click(img, spot, what="prośba o pomoc sojuszu (leczenie)")
        time.sleep(1.5)
        img2 = r.frame()
        words = r.v.ocr_words(img2) if img2 is not None else []
        H = img2.height if img2 is not None else 720
        if any(_norm(w.text).startswith(("hospital", "healing")) for w in words):
            auto = [w.cy for w in words if _norm(w.text) in ("auto", "received", "medical")]
            b = next((w for w in words if _norm(w.text) == "help" and w.cy > 0.6 * H
                      and all(abs(w.cy - y) > 0.02 * H for y in auto)), None)
            near = [w for w in words if b is not None and abs(w.cx - b.cx) < 80 and abs(w.cy - b.cy) < 30]
            if b is not None and not any(_norm(w.text).startswith(("speed", "finish", "diamond", "buy"))
                                         for w in near):
                r._click(img2, (b.cx, b.cy), what="Help (szpital)")
                time.sleep(1.0)
            r.to_base()
        self.helped += 1
        r.log.append("leczenie: poprosiłam sojusz o pomoc")
        return True

    def counts(self, img, hs) -> list:
        """The number box right of each slider (the units chosen for healing)."""
        W, H = img.size
        lo = SLIDER_X[0] * W / 1280
        # the whole-screen read sees these numbers (10.12 00:17: "48" at 744,316); a small crop
        # of one box often gives Windows OCR nothing
        page = self.r.v.ocr_words(img)
        out = []
        for x, y in hs:
            near = [w for w in page if COUNT_X[0] * W <= w.cx <= COUNT_X[1] * W and abs(w.cy - y) < 0.03 * H]
            text = " ".join(w.text for w in near)
            if not re.search(r"[0-9OoDQ]", text):
                text = " ".join(w.text for w in self._box(img, (COUNT_X[0] * W, y - 0.025 * H, COUNT_X[1] * W, y + 0.025 * H), 3))
            # a lone "0" comes out as "O" / nothing (10.12 00:17: two boxes "0" unread -> no typing)
            text = text.translate(str.maketrans("OoDQIl|", "0000111"))
            digits = re.sub(r"[^0-9]", "", text)
            if digits and len(digits) <= 6:
                out.append(int(digits))
            else:
                # the handle right at the left end: 0 (48 of 3,926 sits only 1.5 px further)
                out.append(0 if x <= lo + 0.8 * W / 1280 else None)
        return out

    def _type_counts(self, img, hs, k: float) -> int:
        """Every chosen count x k (at least 1 less), typed into its box. 0 = nothing typed
        (a box unread -> the sliders instead)."""
        r = self.r
        W, H = img.size
        ns = self.counts(img, hs)
        r.log.append("leczenie: liczby w okienkach: " + ", ".join("?" if n is None else str(n) for n in ns))
        if not ns or any(n is None for n in ns):
            return 0
        typed = 0
        for (_, y), n in zip(hs, ns):
            if n <= 0:
                continue
            new = max(0, min(n - 1, int(n * k)))
            if not r.v.type_into(img, ((COUNT_X[0] + COUNT_X[1]) / 2 * W, y), str(new)):
                r.log.append("leczenie: wpisywanie liczby przerwane — " + ("; ".join(r.v.log) or "?"))
                return typed
            typed += 1
            time.sleep(0.4)
            # a tap on the empty part of the list: the number is taken, the keyboard closed
            r._click(img, (EMPTY_SPOT[0] * W, EMPTY_SPOT[1] * H), what="szpital (zatwierdzenie liczby)")
            time.sleep(0.5)
        if typed:
            r.log.append(f"leczenie: wpisane mniejsze liczby ({', '.join(str(n) for n in ns)} × {k:.2f})")
        return typed

    def run(self, max_s: int = MAX_HEAL_S) -> str:
        r = self.r
        try:
            got = self.open()
            if got is None:
                if self.helped:
                    return "leczenie trwa — poproszony sojusz o pomoc"
                return ("leczenie: odebrane wyleczone; " if self.collected else "leczenie: ") + \
                    "nie ma ikony szpitala (nikt więcej ranny)"
            img, words = got
            text = " ".join(w.text for w in words)
            m = re.search(r"Units\W*([\d,.]+)\s*/", text)
            if m:
                self.injured = int(re.sub(r"\D", "", m.group(1)) or 0)
            if any(_norm(w.text).startswith("healing") for w in words):
                left = parse_time(text)
                self.left = left if left is not None else -1          # -1: running, time unread
                return f"leczenie trwa — zostało {fmt(left)} (ranni {self.injured if self.injured is not None else '?'})"
            handles = slider_handles(img)
            if not handles:
                return f"leczenie: nie widzę suwaków (ranni {self.injured if self.injured is not None else '?'})"
            # the game keeps the sliders where they were left (operator 09.12): set once to <= 1 h,
            # every next heal is just "Heal". No "Select all" -- that would undo it.
            t = self.heal_time(img)
            if t is None:
                r.log.append("leczenie: nie odczytałam czasu na przycisku Heal — nic nie leczę")
                r.failure = (img, words, "szpital — czas Heal")
                return "leczenie: czas nieczytelny"
            W = img.width
            s = W / 1280
            lo = SLIDER_X[0] * s
            hi = SLIDER_X[1] * s
            if MIN_HEAL_S <= t <= max_s:
                r.log.append(f"leczenie: suwaki zostały ustawione — {fmt(t)}, od razu Heal")
            for _ in range(6):
                hs = slider_handles(img)
                full = all(x >= hi - 3 for x, _ in hs)
                if t <= max_s and (t >= MIN_HEAL_S or full or t == 0):
                    break
                # too long: every kind down by the same share; much shorter than an hour (09.12:
                # 22 min each hour): up -- all kinds to one common share of their bar
                k = max_s * 0.92 / t
                share = sum(min(1.0, (x - lo) / (hi - lo)) for x, _ in hs) / max(1, len(hs))
                moved = 0
                if k < 1:
                    # the slider is far too coarse (10.12: 48 of 3,926 Charge Knights = 1:01:27,
                    # 1 px = ~28 units): type the counts into the number boxes instead
                    moved = self._type_counts(img, hs, k)
                for x, y in ([] if moved else hs):
                    if k < 1:
                        # at least a few px down (10.12 00:04: 1:03:26 -- handles near the left end
                        # moved < 2 px by the share, none was dragged, 7× the same time)
                        target = max(lo, min(lo + (x - lo) * k, x - 5 * s))
                    else:
                        target = lo + min(1.0, share * k) * (hi - lo)
                    if abs(target - x) > 2:
                        moved += 1
                        if not r.v.drag(img, (x, y), (target, y), steps=14, hold=0.25):
                            r.log.append("leczenie: przerwane (ruszyłeś myszą)")
                            return "leczenie: przerwane"
                        time.sleep(0.5)
                        img = r.frame() or img
                if not moved:
                    r.log.append("leczenie: suwaków nie da się już przesunąć")
                    break
                time.sleep(0.8)
                img = r.frame()
                if img is None:
                    return "leczenie: brak obrazu"
                t = self.heal_time(img)
                if t is None:
                    return "leczenie: czas nieczytelny po przesunięciu"
            if t > max_s:
                r.failure = (img, r.v.ocr_words(img), "szpital — suwaki")       # to see why
                return f"leczenie: nie zeszłam do {fmt(max_s)} (jest {fmt(t)}) — nie leczę"
            if t == 0:
                return "leczenie: nic nie wybrane"
            # the blue Heal button: its word, right half of the button row -- never Finish Now
            words = r.v.ocr_words(img)
            H = img.height
            heal = next((w for w in words if _norm(w.text) == "heal" and w.cx > 0.53 * W and w.cy > 0.8 * H), None)
            spot = (heal.cx, heal.cy + 6 * s) if heal is not None else (0.582 * W, 0.872 * H)
            near = [w for w in words if abs(w.cx - spot[0]) < 60 * s and abs(w.cy - spot[1]) < 25 * s]
            if any(_norm(w.text).startswith(("finish", "now", "diamond")) for w in near):
                r.log.append("leczenie: przy przycisku jest Finish Now — nie klikam")
                return "leczenie: zatrzymane (Finish Now)"
            r._click(img, spot, what=f"Heal ({fmt(t)})")
            time.sleep(1.8)
            img = r.frame()
            words = r.v.ocr_words(img) if img is not None else []
            # "Healing" -- or the hospital window gone (it mostly just closes after Heal: 10.12
            # the nurse came back every ~20-40 min while each log said "I don't see Healing")
            ok = any(_norm(w.text).startswith("healing") for w in words) or (
                img is not None and not any(_norm(w.text).startswith(("duration", "selectall", "injured")) for w in words))
            if True:
                # right away: the handshake on the icon -> the alliance helps (operator 09.12).
                # (After Heal the window often just closes -- no "Healing" to read: look anyway.)
                time.sleep(0.8)
                r.to_base()
                img = r.frame()
                if img is not None and r.scene() == "BAZA":
                    from peva.hands.routines import Gatherer
                    Gatherer(r).to_map()
                    img = r.frame()
                if img is not None:
                    self.ask_help(img)
            if t:
                self.left = int(t)
            return (f"leczenie: wysłane na {fmt(t)}" if ok else "leczenie: kliknięte Heal, nie widzę „Healing”") + \
                (f" (ranni {self.injured})" if self.injured is not None else "")
        finally:
            time.sleep(0.6)
            r.to_base()


def claim_all_button(img):
    """The radar's orange "Claim All" (bottom centre): its centre, or None.
    By colour -- the white text on orange is often not read (09.12 03:19: 0 claimed)."""
    import numpy as np
    W, H = img.size
    x0, y0 = int(0.4 * W), int(0.9 * H)
    a = np.asarray(img.convert("RGB").crop((x0, y0, int(0.6 * W), H))).astype(int)
    m = (a[..., 0] > 220) & (a[..., 1] > 120) & (a[..., 1] < 215) & (a[..., 2] < 95)
    if m.sum() < 1200 * (W / 1280) ** 2:
        return None
    ys, xs = np.where(m)
    if xs.max() - xs.min() < 80 * W / 1280:
        return None
    return float(x0 + (xs.min() + xs.max()) / 2), float(y0 + (ys.min() + ys.max()) / 2)


RADAR_BACK = (0.392, 0.936)            # the radar's round back arrow (record_20261209_020142)


class Radar:
    def __init__(self, routines) -> None:
        self.r = routines
        self.events = None                     # "2/38": events found
        self.hold = False                      # the day before Friday / Monday: no Claim All (operator 10.12)

    def _read(self, img, box, sc=2):
        from peva.hands.verify import Word
        x0, y0, x1, y1 = (int(v) for v in box)
        crop = img.crop((x0, y0, x1, y1)).resize(((x1 - x0) * sc, (y1 - y0) * sc))
        return [Word(w.text, x0 + w.x / sc, y0 + w.y / sc, w.w / sc, w.h / sc) for w in self.r.v.ocr_words(crop)]

    def agent(self) -> str | None:
        """The glowing portrait (walkie-talkie) top-left of the radar: shown only when it
        has something -- a tap gives free radars (operator 09.12)."""
        import cv2
        import numpy as np
        r = self.r
        img = r.frame()
        if img is None:
            return None
        tpl = cv2.imread(str(TEMPLATES / "radar_agent.png"))
        if tpl is None:
            return None
        W, H = img.size
        s = W / 1280
        x0, y0 = int(0.36 * W), int(0.06 * H)
        area = cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR)[y0:int(0.32 * H), x0:int(0.5 * W)]
        t = cv2.resize(tpl, (max(8, int(tpl.shape[1] * s)), max(8, int(tpl.shape[0] * s))))
        if t.shape[0] >= area.shape[0] or t.shape[1] >= area.shape[1]:
            return None
        res = cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(res)
        if mx < 0.75:
            return None
        spot = (x0 + loc[0] + t.shape[1] / 2, y0 + loc[1] + t.shape[0] / 2)
        r._click(img, spot, what="radar: świecąca postać")
        time.sleep(2.0)
        img = r.frame()
        words = r.v.ocr_words(img) if img is not None else []
        if img is not None and any(_norm(w.text) == "go" and w.cy > 0.86 * img.height for w in words):
            # a radar marker, not the agent (11.12 02:19: a chopper marker's "GO" panel stayed open)
            r._click(img, (0.5 * img.width, 0.13 * img.height), what="radar: puste miejsce (to nie postać)")
            time.sleep(1.0)
            return None
        if any(_norm(w.text).startswith(("purchase", "buy", "worth")) or "us$" in w.text.lower() for w in words):
            r.log.append("radar: po postaci widzę płatne — nic nie klikam")
        else:
            b = next((w for w in words if _norm(w.text) in ("claim", "collect", "receive", "claimall")), None)
            if b is not None:
                r._click(img, (b.cx, b.cy), what=f"radar: {b.text}")
                time.sleep(1.2)
        r._dismiss_rewards()
        return "darmowe radary od postaci odebrane"

    def run(self) -> str:
        r = self.r
        claimed = 0
        try:
            if not r.to_base():
                return "radar: nie wróciłam do bazy"
            spot = img = None
            for attempt in range(2):
                img = r.frame()
                spot = find_icon(img, "radar_icon.png", 0.75) if img is not None else None
                if spot is None and attempt == 0 and r.scene() == "BAZA":
                    from peva.hands.routines import Gatherer
                    Gatherer(r).to_map()
                    continue
                break
            if spot is None:
                return "radar: nie widzę ikony radaru"
            r._click(img, spot, what="radar")
            time.sleep(2.0)
            opened = False
            for _ in range(6):
                img = r.frame()
                if img is None:
                    break
                W, H = img.size
                top = self._read(img, (0.36 * W, 0, 0.64 * W, 0.08 * H))
                m = re.search(r"(\d{1,3})\s*/\s*(\d{2,3})", " ".join(w.text for w in top))
                if not m:                                   # (10.12 09:08: "17/38" not read by Windows)
                    from farm import gpu_ocr
                    m = re.search(r"(\d{1,3})\s*/\s*(\d{2,3})", " ".join(
                        t for t, _ in gpu_ocr.lines(img.crop((int(0.36 * W), 0, int(0.64 * W), int(0.08 * H))))))
                if m:
                    self.events = f"{m.group(1)}/{m.group(2)}"
                    opened = True
                if self.hold:                               # tasks stay unclaimed: their points count tomorrow
                    opened = opened or m is not None
                    break
                bottom = self._read(img, (0.36 * W, 0.88 * H, 0.64 * W, H))
                if any(_norm(w.text).startswith(("worth", "purchase", "buy")) or "us$" in w.text.lower()
                       for w in bottom):
                    break                                   # the ad's price, never
                word = next((w for w in bottom if _norm(w.text).startswith("claim")), None)
                c = (word.cx, word.cy) if word is not None else claim_all_button(img)
                if c is None:
                    break
                opened = True
                r._click(img, c, what="Claim All (radar)")
                claimed += 1
                time.sleep(1.5)
                r._dismiss_rewards()
                if claimed >= 4:                            # the operator pressed it 4x
                    break
            if not opened and claimed == 0:
                img = r.frame()
                if img is not None:
                    r.failure = r.failure or (img, [], "radar — okno")
                return "radar: okno radaru się nie otworzyło (albo nic do odebrania)"
            agent = self.agent()
            if self.hold:
                return "radar: Claim All wstrzymane (jutro piątek/poniedziałek — punkty Alliance Duel)" + \
                    (f" (zdarzenia {self.events})" if self.events else "") + (f"; {agent}" if agent else "")
            return f"radar: Claim All {claimed}×" + (f" (zdarzenia {self.events})" if self.events else "") + \
                (f"; {agent}" if agent else "")
        finally:
            time.sleep(0.6)
            self.close()
            r.to_base()

    def close(self) -> None:
        """Out of the radar: a selected marker's panel ("Explore Treasure ... GO") hides the back
        arrow -- a tap on the empty top of the radar first, then the back arrow (operator
        09.12: 0.392, 0.936). 11.12 02:19-02:47: 27 min of "back to the base: did not work"."""
        r = self.r
        for _ in range(3):
            img = r.frame()
            if img is None or r.scene() in ("BAZA", "MAPA"):
                return
            W, H = img.size
            bottom = self._read(img, (0.36 * W, 0.86 * H, 0.64 * W, H))
            if any(_norm(w.text) == "go" for w in bottom):
                r._click(img, (0.5 * W, 0.13 * H), what="radar: puste miejsce (zamknięcie panelu)")
                time.sleep(1.0)
                img = r.frame()
                if img is None:
                    return
            r._click(img, (RADAR_BACK[0] * W, RADAR_BACK[1] * H), what="radar: strzałka wstecz")
            time.sleep(1.5)
