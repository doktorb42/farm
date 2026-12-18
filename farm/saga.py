"""Survival Saga: squad 1 against the Saga zombies (operator 15.12, record_20261215_195612).

The event comes every week (Sunday on, 13.-16.12 this time). The skull on the left of the
map ("3/15" under it: today's kills) always leads to the next Saga zombie; each one is
stronger (14.7M -> 17.7M -> 20.6M -> 21.0M on 15.12). The rewards are good (orange hero
fragments, orange skill books), the cost is 8 fuel an attack and a few wounded.

The operator's rules:
  - squad 1 only, and only when it is home ("zz"): attack, wait for it to come back, again;
  - also against a stronger zombie (research gives extra damage) -- but the bot stops for
    the day after a lost fight (the kill counter did not go up) and never attacks one more
    than 1.5x its own power;
  - after kills: "Battle Rewards" -> "Claim All".

From the recording (1280x720): the skull (29, 485), its counter (20, 510) -> the zombie's
popup "Lv.1 Saga Zombie ... Recommended Power: 14,700,000" with Team Up / Attack (671, 411)
-> the quick march popup: squad 1 framed, "2,520/2,520", "24.9M" (ours) vs "14.7M" (theirs),
"Piece of Cake", March (613, 497) with "-8" fuel.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from peva.hands.verify import _norm

SKULL = (0.023, 0.674)
COUNTER = (0.0, 0.69, 0.06, 0.73)        # "3/15" under the skull (share of the frame)
ATTACK = (0.523, 0.567)                  # the zombie popup's Attack, when OCR misses it
REWARDS = (0.052, 0.811)                 # the left "Battle Rewards" chest (after kills)
# the Saga window at 15/15 (the skull opens it then): the progress chests 3/6/9/12/15
# (record 15.12 21:57: chest, "Congratulations!", a tap, the next chest)
CHESTS_X = (556, 610, 665, 719, 773)     # px @1280
CHESTS_Y = 540
DISMISS = (640, 640)                     # a blank spot: closes "Congratulations!"
MAX_MISSES = 3                           # skull counter unread this many times in a row: event off
MAX_LOSSES = 3                           # lost fights (by the mail) before the Saga stops for the day
LOSS_PAUSE_S = 3600                      # after a lost fight: an hour for healing / research
MAX_RATIO = 1.5                          # never against a zombie this much stronger than us
# "24.9M  22.9M" over March: screenshot 15.12 20:53 -- the powers sit ~118 px above March;
# the old box (-100..-70) read the heroes' row (774, 1.7K, 4.8K) instead
POWERS_FROM_MARCH = (-140, -140, 140, -106)   # (px @1280)
MIN_POWER = 1e6                          # a squad / zombie power is millions; less = a troop count
RECOMMENDED = re.compile(r"recommended\s*power\W*([\d][\d,. ]{4,})", re.I)
# the attack popup has one row more than gathering's (Auto Return / Equalize Units): the
# squads sit 26 px lower against March (record 15.12: March (612, 501), squad 1 (776, 372))
SQUADS = {1: (164, -129), 2: (164, -89), 3: (164, -49)}
AMOUNT = re.compile(r"(\d+(?:[.,]\d+)?)\s*([KMGB])\b", re.I)


def amount(text: str) -> float | None:
    m = AMOUNT.search(text or "")
    if not m:
        return None
    return float(m.group(1).replace(",", ".")) * {"k": 1e3, "m": 1e6, "g": 1e9, "b": 1e9}[m.group(2).lower()]


LEVELS = Path(__file__).with_name("saga_levels.json")   # from the game's tables (15.12)
DIFFICULTY = "10009"                     # Difficulty IX "Pale Glutton": 14.7M .. 24.7M


def expected_power(kills: int, difficulty: str = DIFFICULTY) -> float | None:
    """The power of the zombie after `kills` kills, from the game's own Saga table --
    15.12 the screen showed exactly these: 14.7M, 17.7M, 20.6M, 21.0M, ... 23.8M."""
    try:
        powers = json.loads(LEVELS.read_text(encoding="utf-8"))["difficulties"][difficulty]["zombie_power"]
    except (OSError, ValueError, KeyError):
        return None
    return float(powers[kills]) if 0 <= kills < len(powers) else None


def recommended(text: str) -> float | None:
    """The zombie popup's "Recommended Power: 22,900,000" -> 22.9e6 (its power, 15.12)."""
    m = RECOMMENDED.search(text or "")
    if not m:
        return None
    digits = re.sub(r"\D", "", m.group(1))
    return float(digits) if digits and len(digits) >= 6 else None


def skull_pink(img) -> bool:
    """At 15/15 the skull turns pink (record 15.12 21:57) and its pale "15/15" is hard to
    read: a pink skull means "all down" -- the Saga window then says "Cleared" or not."""
    W, H = img.size
    x1, y1, x2, y2 = 0, int(0.653 * H), int(0.036 * W), int(0.711 * H)
    rgb = img.convert("RGB").crop((x1, y1, x2, y2))
    n = sum(1 for r, g, b in rgb.getdata() if r > 180 and b > 160 and g < 90)
    return n >= 60 * (W / 1280) ** 2


def counter_mask(crop):
    """The tiny yellow "10/15" on the olive ground: only the yellow letters, black on white,
    6x larger (routine_20261215_211547: unreadable as it is, "10/15" this way)."""
    from PIL import Image
    rgb = crop.convert("RGB")
    out = Image.new("L", rgb.size, 255)
    px, op = rgb.load(), out.load()
    for y in range(rgb.height):
        for x in range(rgb.width):
            r, _g, b = px[x, y][:3]
            if r >= 192 and r - b >= 88:
                op[x, y] = 0
    out = out.resize((rgb.width * 6, rgb.height * 6), Image.LANCZOS)
    return out.convert("RGB")


def kills(text: str) -> tuple[int, int] | None:
    """ "3/15" -> (3, 15)."""
    m = re.search(r"(\d{1,2})\s*/\s*(\d{1,2})", text or "")
    if not m:
        return None
    a, b = int(m.group(1)), int(m.group(2))
    return (a, b) if 0 <= a <= b <= 99 and b >= 5 else None


def framed_squad(img, m, selected_squad) -> tuple[int | None, dict]:
    """Which squad is framed, trying a few vertical shifts: OCR's "March" sits ~8 px above
    the button's middle (the "-8" fuel under it), the button found by its look does not
    (15.12 20:18: squad 1 home with "zz", yet not seen as framed)."""
    for shift in (0, 8, -8, 4, -4, 12):
        offs = {n: (ox, oy + shift) for n, (ox, oy) in SQUADS.items()}
        n = selected_squad(img, m, offs)
        if n is not None:
            return n, offs
    return None, SQUADS


def wants_squad1(day: dict) -> bool:
    """Today's Saga is open (the skull seen, kills left, no lost fight): squad 1 stays home
    for it -- not sent gathering (operator 15.12)."""
    return bool(day.get("saga_open")) and not day.get("saga_stop")


def report_after(at: float, path=None) -> str | None:
    """The result of our first attack on a non-player after `at`, from the readable export
    (scan.live keeps scan/test_output/raporty/bitwy.csv fresh; operator 15.12: "the mail says
    it" -- e.g. 2026-12-15 20:03:58 atak;wygrana;...;(nie gracz)). -> "wygrana" / "przegrana"."""
    import csv
    from pathlib import Path
    path = Path(path) if path else Path(__file__).resolve().parents[1] / "scan" / "test_output" / "raporty" / "bitwy.csv"
    try:
        with path.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f, delimiter=";"))
    except OSError:
        return None
    best = None
    for row in rows:
        try:
            t = time.mktime(time.strptime(row["czas_bitwy"], "%Y-%m-%d %H:%M:%S"))
        except (KeyError, ValueError):
            continue
        if t >= at - 5 and row.get("strona") == "atak" and "nie gracz" in (row.get("przeciwnik") or ""):
            if best is None or t < best[0]:
                best = (t, row.get("wynik") or "")
    return best[1] if best else None


def decide(ours: float | None, theirs: float | None) -> tuple[bool, str]:
    """Attack or not, from the march popup's two powers."""
    if not ours or not theirs:
        # 15.12 20:07: no powers, only "Outcome uncertain" -- and the fight was won; the
        # operator: try (a lost fight stops the Saga for the day anyway)
        return True, "mocy nie widać (wynik niepewny) — próbuję"
    if theirs > MAX_RATIO * ours:
        return False, f"zombie {theirs / 1e6:.1f}M to ponad {MAX_RATIO}× nasze {ours / 1e6:.1f}M"
    return True, f"{ours / 1e6:.1f}M vs {theirs / 1e6:.1f}M"


class Saga:
    def __init__(self, routines, day: dict) -> None:
        self.r = routines
        self.d = day                       # today's state: saga_pending, saga_stop, saga_kills

    def _counter(self, img):
        from peva.hands.routines import Gatherer
        W, H = img.size
        box = (COUNTER[0] * W, COUNTER[1] * H, COUNTER[2] * W, COUNTER[3] * H)
        g = Gatherer(self.r)
        k = kills(" ".join(g._read(img, box)))
        if k is None:                     # 15.12 21:03-21:15: "10/15" missed three times
            m = counter_mask(img.crop(tuple(int(v) for v in box)))
            k = kills(" ".join(g._read(m, (0, 0, m.width, m.height))))
        if k is None and skull_pink(img):
            k = (int(self.d.get("saga_top") or 15),) * 2
        return k

    def run(self) -> str:
        r = self.r
        from peva.hands.routines import Gatherer, r_words, selected_squad, sleeping
        if self.d.get("saga_stop"):
            return "saga: na dziś koniec (" + str(self.d.get("saga_stop")) + ")"
        if not r.to_base():
            return "saga: nie wróciłam na mapę"
        img = r.frame()
        if img is None:
            return "saga: brak obrazu"
        k = self._counter(img)
        if k is None:                     # a popup or a march over the skull: one more look
            time.sleep(2)
            img = r.frame()
            k = self._counter(img) if img is not None else None
        if k is None:
            misses = int(self.d.get("saga_misses") or 0) + 1
            self.d["saga_misses"] = misses
            # 16.12: 96 misses in a night after 15/15 -- the round was over, the skull gone.
            # One or two misses: a popup; the third in a row: the event is not on now
            if self.d.get("saga_top") and misses < MAX_MISSES:
                if img is not None and misses == 1:   # one picture, not one every 6 min
                    r.failure = (img, [], "saga — licznik czaszki")
                return "saga: nie odczytałam licznika czaszki — spróbuję za chwilę"
            self.d["saga_open"] = False
            return "saga: nie widzę czaszki z licznikiem — wydarzenia teraz nie ma"
        self.d["saga_misses"] = 0
        done, top = k
        self.d["saga_open"] = done < top
        self.d["saga_done"], self.d["saga_top"] = done, top        # the day plan's row
        pending = self.d.get("saga_pending")
        if pending:
            res = report_after(float(pending["at"]))
            if res is None and done <= int(pending["done"]) and time.time() - float(pending["at"]) < 15 * 60:
                return "saga: czekam na raport z ostatniej walki"
            self.d["saga_pending"] = None
            # operator 15.12: many errors -- only the MAIL says lost; a counter that did not
            # move (a misread, or the march never left) is no loss: try again
            if res == "przegrana":
                losses = int(self.d.get("saga_losses") or 0) + 1
                self.d["saga_losses"] = losses
                if losses >= MAX_LOSSES:
                    self.d["saga_stop"] = f"przegrana {losses}× (ostatnio przy {done}/{top})"
                    return f"saga: {losses}. przegrana walka — na dziś koniec"
                self.d["saga_wait_until"] = time.time() + LOSS_PAUSE_S
                return f"saga: przegrana walka ({losses}/{MAX_LOSSES}) — spróbuję za godzinę (leczenie)"
            if res == "wygrana" and done >= top:
                self.d["saga_complete"] = True          # 15/15 and the mail says won
        if done >= top:
            seen = int(self.d.get("saga_full_seen") or 0) + 1
            self.d["saga_full_seen"] = seen
            if seen >= 2:                               # 15/15 read twice: no misread
                self.d["saga_complete"] = True
        else:
            self.d["saga_full_seen"] = 0
            self.d["saga_complete"] = False
        if done > int(self.d.get("saga_kills") or 0):
            self.d["saga_kills"] = done
            self._claim()
            img = r.frame() or img
        if done >= top:
            if not self.d.get("saga_chests_done"):
                return self._chests(img)
            if self.d.get("saga_complete"):
                return f"saga: {done}/{top} — zaliczone"
            return f"saga: {done}/{top} — sprawdzę jeszcze raz, zanim uznam za zaliczone"
        r._click(img, (SKULL[0] * img.width, SKULL[1] * img.height), what="czaszka Sagi")
        time.sleep(2.0)
        img = r.frame()
        if img is None:
            return "saga: brak obrazu"
        words = r_words(r, img)
        seen = _norm(" ".join(w.text for w in words))
        # 15.12 21:20-21:35: the popup was open, OCR read "Lv.11-Sag" + "Zombie" -- any of
        # "saga", "sag… zombie" or the zombie's "Recommended Power" is the popup
        if not ("saga" in seen or re.search(r"sag\w*\W*zombie", seen) or "recommended" in seen):
            r.failure = (img, words, "saga — okienko zombie")
            return "saga: po czaszce nie widzę „Saga Zombie”"
        rec = recommended(" ".join(w.text for w in words))   # the zombie's power, before Attack
        att = [w for w in words if _norm(w.text) == "attack"]
        spot = (att[0].cx, att[0].cy - 0.03 * img.height) if att else (ATTACK[0] * img.width, ATTACK[1] * img.height)
        r._click(img, spot, what="Attack (Saga)")
        time.sleep(1.5)
        g = Gatherer(r)
        img = r.frame()
        m = g._march_word(img) if img is not None else None
        if m is None:
            r.failure = (img, [], "saga — okno marszu")
            return "saga: nie ma okna marszu"
        sx = img.width / 1280
        sel, offs = framed_squad(img, m, selected_squad)
        ox, oy = offs[1]
        tx, ty = m.cx + ox * sx, m.cy + oy * sx
        if sel != 1:
            r._click(img, (tx, ty), what="oddział 1")
            time.sleep(0.8)
            img = r.frame()
            m = g._march_word(img) if img is not None else None
            sel, offs = framed_squad(img, m, selected_squad) if m is not None else (None, SQUADS)
            ox, oy = offs[1]
            tx, ty = (m.cx + ox * sx, m.cy + oy * sx) if m is not None else (tx, ty)
            if m is None or sel != 1:
                if img is not None:
                    r.failure = (img, [], "saga — oddział 1 nie zaznaczony (na mapie?)")
                    g._cancel_march(img)
                return "saga: oddział 1 nie do wybrania (pewnie na zbieraniu) — czekam, aż wróci"
        tbox = (tx - 32 * sx, ty + 8 * sx, tx + 32 * sx, ty + 27 * sx)
        under = " ".join(g._read(img, tbox))           # a timer under the face = out on the map
        if re.search(r"\d+\s*[hms]\b|\d+:\d+", under, re.I) and not sleeping(img, tx, ty):
            g._cancel_march(img)
            return "saga: oddział 1 nie jest w domu (brak „zz”) — poczekam"
        b = POWERS_FROM_MARCH
        box = (m.cx + b[0] * sx, m.cy + b[1] * sx, m.cx + b[2] * sx, m.cy + b[3] * sx)
        mid = m.cx
        ours = theirs = None
        for w in g._ocr_box(img, box) + g._ocr_box(img, box, 1):
            v = amount(w.text)
            if v and v >= MIN_POWER:
                if w.cx < mid and ours is None:
                    ours = v
                elif w.cx >= mid and theirs is None:
                    theirs = v
        if theirs is None and rec:
            theirs = rec
        if theirs is None:                       # the game's own table: the next zombie's power
            theirs = expected_power(int(self.d.get("saga_kills") or 0))
        ok, why = decide(ours, theirs)
        if not ok:              # only "over 1.5x" refuses
            g._cancel_march(img)
            self.d["saga_wait_until"] = time.time() + LOSS_PAUSE_S   # not the day's end: a misread
            return f"saga: nie atakuję — {why} — spróbuję za godzinę"     # or stronger squad later
        self.d["saga_pending"] = {"at": time.time(), "done": done}
        r._click(img, (m.cx, m.cy), what=f"March (Saga, {why})")
        time.sleep(1.5)
        return f"saga: atak {done + 1}/{top} — {why}"

    def _chests(self, img) -> str:
        """15/15: the skull opens the Saga window -- the progress chests claimed one by one;
        "Cleared" there is the game's own word that the round is done."""
        r = self.r
        from peva.hands.routines import r_words
        sx, sy = img.width / 1280, img.height / 720
        r._click(img, (SKULL[0] * img.width, SKULL[1] * img.height), what="czaszka Sagi (skrzynie)")
        time.sleep(2.0)
        img = r.frame()
        if img is None:
            return "saga: brak obrazu"
        seen = _norm(" ".join(w.text for w in r_words(r, img)))
        if "survivalsaga" not in seen:
            r.failure = (img, [], "saga — okno Sagi (skrzynie)")
            r.to_base()
            return "saga: 15/15, ale okno Sagi się nie otworzyło"
        if "cleared" in seen or "completedallchallenges" in seen:
            self.d["saga_complete"] = True
        got = 0
        for x in CHESTS_X:
            if "clearedthisstage" in seen:          # every chest taken: the bar is gone
                break
            r._click(img, (x * sx, CHESTS_Y * sy), what=f"skrzynia Sagi ({x})")
            time.sleep(1.3)
            img = r.frame()
            if img is None:
                break
            seen = _norm(" ".join(w.text for w in r_words(r, img)))
            if "congrat" in seen:
                got += 1
            r._click(img, (DISMISS[0] * sx, DISMISS[1] * sy), what="zamknij nagrodę")
            time.sleep(1.0)
            img = r.frame()
            if img is None:
                break
            seen = _norm(" ".join(w.text for w in r_words(r, img)))
        if "clearedthisstage" in seen:
            self.d["saga_chests_done"] = True
            self.d["saga_complete"] = True
        r.to_base()
        done = "wszystkie odebrane" if self.d.get("saga_chests_done") else "jeszcze nie wszystkie"
        return f"saga: skrzynie Sagi: {got} odebrane ({done})"

    def _claim(self) -> None:
        """ "Battle Rewards" (the chest on the left after kills) -> "Claim All"."""
        r = self.r
        img = r.frame()
        if img is None:
            return
        r._click(img, (REWARDS[0] * img.width, REWARDS[1] * img.height), what="Battle Rewards (Saga)")
        time.sleep(1.5)
        img = r.frame()
        if img is None:
            return
        from peva.hands.routines import r_words
        words = r_words(r, img)
        if not any("battle" in _norm(w.text) for w in words):
            r.to_base()
            return
        claim = [w for w in words if _norm(w.text).startswith("claim")]
        if claim:
            r._click(img, (claim[0].cx, claim[0].cy), what="Claim All (Saga)")
            time.sleep(1.5)
            r._dismiss_rewards()
            r.log.append("saga: nagrody za walki odebrane")
        r.to_base()
