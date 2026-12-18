"""Season 2 hunting: Snow Leopards for Frost Core (plan S2-6).

From the operator's recording record_20261217_034135 (17.12 03:41) and his screenshot:
  map -> magnifier (bottom left) -> the search panel's first tile "Snow Leopard" -> its level bar
  ("-" / "+", "Lv.N" above; the bar only reaches the highest level unlocked: a first kill of
  Lv.N opens Lv.N+1) -> Search -> the map centres the leopard with its popup open:
  "Lv.2 Snow Leopard", "Today's Claims: 0/30", Kill Reward (Frost Core 270 at Lv.2),
  "Monster Virus Resistance: 30", "My Virus Resistance: 180", "Recommended Power: 1,500,000",
  fuel 8 -> "Attack" -> the march window (squad 1, 25.2M vs 1.5M "Piece of Cake",
  Auto Return ticked) -> March.

The level: the highest the search bar allows whose resistance the game tables ask for
(farm/season_creeps.json, "resistance" = the popup's Monster Virus Resistance, checked: Lv.2 = 30)
is not above ours. The popup is read before the attack: a monster needing more resistance than
we have is not attacked (troops do far less damage then -- game text 110332).
Squad 1 only (the strongest), when it is home; it is kept from gathering while claims are left
(like the Saga). 30 claims a day (the popup says so). Never a player, never diamonds.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from peva.hands.verify import _norm

CREEPS = Path(__file__).resolve().parent / "season_creeps.json"
CLAIMS_MAX = 30
ATTACK = (0.498, 0.740)                # the popup's round "Attack" under the leopard (639,535)
EVERY_S = 3 * 60                       # one kill per visit; squad 1 is back in under a minute
FUEL_MIN = 200                         # fuel (8 a march) kept for everything else


def table(kind: str = "Snow Leopard") -> dict:
    try:
        return {int(k): v for k, v in json.loads(CREEPS.read_text(encoding="utf-8"))[kind].items()}
    except (OSError, ValueError, KeyError):
        return {}


def best_level(resistance: int, top: int | None, kind: str = "Snow Leopard") -> int | None:
    """The highest level up to `top` (the search bar's limit) whose resistance we have."""
    t = table(kind)
    ok = [lv for lv, row in t.items() if int(row.get("resistance") or 0) <= resistance
          and (top is None or lv <= top)]
    return max(ok) if ok else None


def popup(words) -> dict:
    """The leopard's popup: {"level", "claims", "claims_max", "monster_res", "my_res"}."""
    out: dict = {}
    text = " ".join(w.text for w in words)
    # the title "Lv.2 Snow Leopard" (OCR: "LV.2Sp"): the first "Lv.N" on top of the popup
    top = min((w.cy for w in words), default=0)
    for w in sorted(words, key=lambda w: (w.cy, w.cx)):
        m = re.match(r"lv\.?\s*(\d{1,2})", w.text.strip(), re.I)
        if m and w.cy - top < 40 and ("snow" in text.lower() or "leopard" in text.lower() or "claims" in text.lower()):
            out["level"] = int(m.group(1))
            break
    m = re.search(r"claims\s*:?\s*(\d{1,2})\s*/\s*(\d{1,2})", text, re.I)
    if m:
        out["claims"], out["claims_max"] = int(m.group(1)), int(m.group(2))
    # the two resistance lines: their number is on the same row, at the right
    for key, label in (("monster_res", "monster"), ("my_res", "my")):
        lab = next((w for w in words if _norm(w.text) == label
                    or _norm(w.text).startswith(label + "virus")), None)        # "MonsterVirus" read as one
        if lab is None:
            continue
        nums = [w for w in words if re.fullmatch(r"\d{1,5}", w.text.strip()) and w.cx > lab.cx
                and abs(w.cy - lab.cy) < max(2 * lab.h, 14)]
        if nums:
            out[key] = int(min(nums, key=lambda w: abs(w.cy - lab.cy)).text.strip())
    return out


def pick_tile(r, g, keys: tuple, label: str, tries: int = 4) -> bool:
    """A season tile of the open search panel by its label (Season 2: Snow Leopard, Frostbane,
    Lumberyard, ...), brought into view with a drag towards the start when not seen."""
    img, words = None, []
    for attempt in range(tries):
        img = r.frame()
        if img is None:
            return False
        W, H = img.size
        words = g._bottom_words(img)
        hit = next((w for w in words if 0.64 * H < w.cy < 0.76 * H and _norm(w.text) in keys), None)
        if hit is not None:
            r._click(img, (hit.cx, hit.cy - 2.0 * hit.h), what=label)
            time.sleep(0.8)
            return True
        y = 0.67 * H
        r._drag(img, (0.44 * W, y), (0.58 * W, y), "przewijanie listy w lewo")
        time.sleep(1.0)
    r.log.append(f"nie widzę „{label}” w wyszukiwaniu")
    r.failure = (img, words, f"wyszukiwanie — {label}")
    return False


def season_carousel(img, words) -> bool:
    """The search panel shows the Season 2 tiles (no Zombie / Boomer there)."""
    H = img.height
    return any(_norm(w.text) in ("snow", "leopard", "snowleopard", "frostbane", "frost")
               for w in words if 0.64 * H < w.cy < 0.76 * H)


def wants_squad1(day: dict) -> bool:
    """Claims left today: squad 1 stays home (not sent gathering), like the Saga."""
    h = day.get("hunt") or {}
    return bool(day.get("hunt_on")) and not h.get("stop") and int(h.get("claims", 0)) < CLAIMS_MAX


class Hunt:
    def __init__(self, routines, store: dict, game_day: str) -> None:
        from peva.hands.routines import Gatherer
        self.r = routines
        self.d = store
        self.g = Gatherer(routines)
        self.g.squads = (1,)
        h = store.get("hunt") or {}
        if h.get("day") != game_day:                     # a new game day: 30 new claims
            h = {"day": game_day, "claims": 0, "kills": 0}
        store["hunt"] = h
        self.h = h

    def _pick_leopard(self) -> bool:
        return pick_tile(self.r, self.g, ("snow", "leopard", "snowleopard", "snowleop"), "Snow Leopard")

    def run(self) -> str:
        r = self.r
        h = self.h
        if h.get("claims", 0) >= CLAIMS_MAX:
            return f"polowanie: dziś {h['claims']}/{CLAIMS_MAX} — koniec na dziś"
        res = int((self.d.get("season") or {}).get("resistance") or 0)
        if res <= 0:
            return "polowanie: nie znam odporności (sezon jeszcze nie odczytany)"
        fuel = self.d.get("fuel_now")
        if fuel is not None and int(fuel) < FUEL_MIN:
            return f"polowanie: paliwo {fuel} — poniżej {FUEL_MIN}, czekam"
        g = self.g
        if not g.to_map():
            return "polowanie: nie weszłam na mapę"
        img = r.frame()
        if img is None:
            return "polowanie: brak obrazu"
        if 1 not in g.idle_squads(img):
            return "polowanie: oddział 1 nie jest w domu — później"
        if not g.open_search() or not self._pick_leopard():
            return "polowanie: wyszukiwanie się nie otworzyło"
        top = g._max_level()
        lv = best_level(res, top)
        if lv is None:
            r._back_out(1)
            return f"polowanie: żaden poziom nie pasuje do odporności {res}"
        g._set_level(lv)
        img = r.frame()
        words = g._bottom_words(img) if img is not None else []
        search = next((w for w in words if _norm(w.text) == "search"), None)
        if search is None:
            r._back_out(1)
            return "polowanie: nie widzę „Search”"
        r._click(img, (search.cx, search.cy), what=f"Search (Snow Leopard Lv.{lv})")
        time.sleep(2.0)
        img = r.frame()
        if img is None:
            return "polowanie: brak obrazu po Search"
        W, H = img.size
        words = g._ocr_box(img, (0.38 * W, 0.08 * H, 0.62 * W, 0.62 * H), 2)
        p = popup(words)
        if not p.get("level") and "claims" in p:
            p["level"] = lv          # 17.12 08:54: a "Jackpot…" banner over its title; the claims line is enough
        if not p.get("level"):
            # no popup yet: the found leopard sits in the centre of the map
            r._click(img, (W / 2, H / 2), what="znaleziony leopard")
            time.sleep(1.0)
            img = r.frame() or img
            words = g._ocr_box(img, (0.38 * W, 0.08 * H, 0.62 * W, 0.62 * H), 2)
            p = popup(words)
            if not p.get("level") and "claims" in p:
                p["level"] = lv
        if not p.get("level"):
            r.failure = (img, words, "polowanie — okienko leoparda")
            g._cancel_march(img)
            return "polowanie: nie odczytałam okienka leoparda — nic nie atakuję"
        if "claims" in p:
            h["claims"] = p["claims"]
            if p["claims"] >= p.get("claims_max", CLAIMS_MAX):
                g._cancel_march(img)
                return f"polowanie: dziś {p['claims']}/{p.get('claims_max', CLAIMS_MAX)} — koniec na dziś"
        need = p.get("monster_res", int(table().get(p["level"], {}).get("resistance") or 0))
        mine = p.get("my_res", res)
        if need > mine:
            g._cancel_march(img)
            return f"polowanie: Lv.{p['level']} wymaga odporności {need}, mam {mine} — nie atakuję"
        r._click(img, (ATTACK[0] * W, ATTACK[1] * H), what=f"Attack (Snow Leopard Lv.{p['level']})")
        time.sleep(1.2)
        img = r.frame()
        m = g._march_word(img) if img is not None else None
        if m is None:
            r.failure = (img, [], "polowanie — okno marszu")
            return "polowanie: nie ma okna marszu"
        from peva.hands.events import RALLY_SQUAD_OFFSET
        from peva.hands.routines import march_button, selected_squad
        # the attack window ("Piece of Cake", troop boxes) has the rally layout: its squads sit
        # 128/88/48 px above the blue button's centre (17.12: with the gathering offsets
        # "squad 1 not selected" 78 times, though it was framed -- checked on the recording)
        sx = img.width / 1280
        b = march_button(img) or m
        if selected_squad(img, b, RALLY_SQUAD_OFFSET) != 1:
            ox, oy = RALLY_SQUAD_OFFSET[1]
            r._click(img, (b.cx + ox * sx, b.cy + oy * sx), what="oddział 1")
            time.sleep(0.8)
            img = r.frame() or img
            b = march_button(img) or b
            if selected_squad(img, b, RALLY_SQUAD_OFFSET) != 1:
                r.failure = (img, [], "polowanie — zaznaczony oddział")
                g._cancel_march(img)
                return "polowanie: nie widzę zaznaczonego oddziału 1 — nie wysyłam"
        m = g._march_word(img) or m
        r._click(img, (m.cx, m.cy), what=f"March (Snow Leopard Lv.{p['level']})")
        time.sleep(1.5)
        h["claims"] = int(h.get("claims", 0)) + 1
        h["kills"] = int(h.get("kills", 0)) + 1
        h["last_level"] = p["level"]
        h["at"] = time.time()
        return (f"polowanie: Snow Leopard Lv.{p['level']} — atak oddziałem 1 "
                f"(odporność {need}/{mine}, dziś {h['claims']}/{CLAIMS_MAX})")
