"""Trucks: plundering other players' trucks and sending PEva's own
(from the operator's recording diagnostics/record_20261126_145949).

HARD RULES (the operator's, checked before every plunder):
  * state 772 is NEVER plundered. Three independent checks: the game's own
    "Hide trucks of this State" box stays ticked, the truck card must read
    "#NNN" != 772, and after "Plunder!" the map popup must read
    "Owner #NNN" with the same number. Anything unreadable = no attack.
  * during SvS (operator sets the enemy state in "Diagnostyka") ONLY that
    state is plundered, never another one (points would be lost).
  * only gold (S-tier) trucks: their cargo carries the gold fragments.
  * only targets clearly weaker than our line-up (enemy <= 80 % of ours).

Others' Trucks (plunder, up to the game's 4 a day):
  map -> truck icon (left column) -> gold truck on the road -> card with an
  ORANGE header (S) -> "Plunder!" -> map popup "Owner #NNN" -> the swords
  "Plunder" under the truck -> line-up (powers read) -> Fight -> skip ->
  Continue.
My Truck (4 a day): "My Truck" -> each green "+" slot -> card; on Wednesday
  and Saturday (game time) refresh with Trade Contracts until S (never when
  no contract is left: a refresh then costs diamonds), other days as it is ->
  Go.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from PIL import Image

from peva.hands.verify import _norm

NEVER_STATE = 772
TRUCK_ICON = (0.017, 0.618)          # map, left column: trucks
HIDE_BOX = (0.022, 0.089)            # "Hide trucks of this State" tick (top-left)
REFRESH_LIST = (0.979, 0.05)        # Others' Trucks: new list
CARD_HEADER = (0.547, 0.687)         # the truck card's header colour sample (orange = S)
CARD_ID = (0.43, 0.655, 0.56, 0.69)  # "#769 Lv.25[KHOX]gnaas" (fractions x0, y0, x1, y1)
CARD_POWER = (0.46, 0.685, 0.54, 0.715)
PLUNDER_BTN = (0.455, 0.86)          # card "Plunder!"
SHARE_BTN = (0.545, 0.855)           # card "Share" -> "[DRL1]nick [#:769 X:760 Y:343]"
SHARE_COPY = (0.593, 0.274)          # Share window: copy icon right of the link
SHARE_CLOSE = (0.606, 0.222)         # Share window: X
MAP_PLUNDER = (0.5, 0.577)           # map: the swords "Plunder" under the truck
FIGHT = (0.555, 0.95)
LINEUP_BACK = (0.019, 0.95)
SKIP = (0.925, 0.833)
OTHERS_TAB = (0.28, 0.955)
MY_TAB = (0.77, 0.955)
MY_REFRESH = (0.602, 0.511)          # My Truck card: refresh with a Trade Contract
MY_GO = (0.5, 0.842)
POWER_RATIO = 0.8
REFRESH_MAX = 30
# the "Refresh anyway?" Tips window (operator recording 17.12): Confirm 564,409, Cancel 711,409,
# the "Don't remind me today." box 575,342 -- 14 px left of its "Don't"
TIPS_CONFIRM = (0.441, 0.568)
TIPS_CANCEL = (0.555, 0.568)
CONFIRM_KEYS = ("confirm", "conf", "cjiif", "onfir")
CHEST_CLOSE = (0.529, 0.683)         # "Congratulations" over the truck details: a tap closes it
DETAILS_BACK = (0.393, 0.947)        # truck "Details": its round back arrow
S_DAYS = (2, 5)                      # Wednesday, Saturday (Monday = 0), game time
TIER_RANK = {"D": 0, "C": 1, "B": 2, "A": 3, "S": 4}


def rules_path(root: Path) -> Path:
    return root / "peva_rules.json"


def load_rules(root: Path) -> dict:
    try:
        d = json.loads(rules_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d["never_state"] = NEVER_STATE                      # not configurable
    import time as _t
    until = d.get("svs_until")
    if d.get("svs_enemy_state") and until and _t.time() > float(until):
        d["svs_enemy_state"] = None                      # SvS is over: every state but 772 again
    return d


def save_rules(root: Path, d: dict) -> None:
    d = {k: v for k, v in d.items() if k != "never_state"}
    rules_path(root).write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def state_of(text: str) -> int | None:
    """"#769 Lv.25[KHOX]gnaas" / "Owner #769 [KHOX]" -> 769."""
    m = re.search(r"#\s*:?\s*([0-9Oo]{3,4})(?![0-9])", text)     # "#769" or the Share link "#:769"
    return int(m.group(1).replace("O", "0").replace("o", "0")) if m else None


def allowed_state(state: int | None, svs_enemy: int | None) -> bool:
    """The plunder rules in one place."""
    if state is None or state == NEVER_STATE:
        return False
    if svs_enemy is not None:
        return state == svs_enemy
    return True


def power_of(text: str) -> float | None:
    """"11.38M" -> 11.38e6, "677.98K" -> 677980."""
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*([KkMmBb])", text)
    if not m:
        return None
    v = float(m.group(1).replace(",", "."))
    return v * {"k": 1e3, "m": 1e6, "b": 1e9}[m.group(2).lower()]


def plunders_today(words) -> int | None:
    """"Plunders Today: 1/4" (OCR: "Today:O/4")."""
    for w in words:
        if "today" in w.text.lower():
            m = re.search(r"([0-9Oo])\s*/\s*4", w.text)
            if m:
                return int(m.group(1).replace("O", "0").replace("o", "0"))
    return None


def trade_count(words) -> int | None:
    """"Today's Trade Count: 1/4"."""
    for w in words:
        if "count" in w.text.lower():
            m = re.search(r"([0-9Oo])\s*/\s*4", w.text)
            if m:
                return int(m.group(1).replace("O", "0").replace("o", "0"))
    return None


def trucks_screen(words, H: int) -> bool:
    return any(_norm(w.text).startswith(("others", "truck")) for w in words if w.cy > 0.9 * H)


def is_s_card(img) -> bool:
    r, g, b = img.convert("RGB").getpixel((int(CARD_HEADER[0] * img.width), int(CARD_HEADER[1] * img.height)))[:3]
    return r > 200 and 140 < g < 215 and b < 120


def gold_trucks(img) -> list[tuple[float, float]]:
    """Gold (S) trucks on the road: orange bodies, top first."""
    import cv2
    import numpy as np
    W, H = img.size
    sx = W / 1280
    a = np.asarray(img.convert("RGB"))
    hsv = cv2.cvtColor(a, cv2.COLOR_RGB2HSV)
    m = ((hsv[..., 0] >= 12) & (hsv[..., 0] <= 24) & (hsv[..., 1] > 120) & (hsv[..., 2] > 150)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    m[: int(0.1 * H)] = 0
    m[int(0.62 * H):] = 0                     # below: the card / tabs
    n, _, st, cents = cv2.connectedComponentsWithStats(m, 8)
    out = []
    for i in range(1, n):
        w, h, area = st[i, 2], st[i, 3], st[i, 4]
        if 25 * sx <= w <= 80 * sx and 8 * sx <= h <= 32 * sx and area > 180 * sx * sx:
            out.append((float(cents[i][0]), float(cents[i][1])))
    return sorted(out, key=lambda p: p[1])


def has_fragment(card) -> bool:
    """The truck card's rewards show the gold "S" fragment (the operator's priority)."""
    import cv2
    import numpy as np
    try:
        tpl = np.asarray(Image.open(Path(__file__).with_name("templates") / "truck_fragment.png").convert("L"))
    except OSError:
        return False
    W, H = card.size
    sx = W / 1280
    if abs(sx - 1) > 0.02:
        tpl = cv2.resize(tpl, (round(tpl.shape[1] * sx), round(tpl.shape[0] * sx)))
    g = np.asarray(card.convert("L").crop((int(0.38 * W), int(0.7 * H), int(0.62 * W), int(0.82 * H))))
    if g.shape[0] < tpl.shape[0] or g.shape[1] < tpl.shape[1]:
        return False
    return float(cv2.minMaxLoc(cv2.matchTemplate(g, tpl, cv2.TM_CCOEFF_NORMED))[1]) >= 0.7


def continue_button(img):
    """The battle result's orange "Continue" (bottom centre), by colour. (x, y) or None."""
    import numpy as np
    W, H = img.size
    a = np.asarray(img.convert("RGB").crop((int(0.46 * W), int(0.81 * H), int(0.54 * W), int(0.85 * H)))).astype(int)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    orange = (r > 220) & (g > 130) & (g < 225) & (b < 120)
    return (0.5 * W, 0.83 * H) if orange.mean() > 0.4 else None


def ready_chests(img) -> list[tuple[float, float]]:
    """My Truck: the golden chest over a truck whose trade is done (record_20261126_192133)."""
    import cv2
    import numpy as np
    try:
        tpl = np.asarray(Image.open(Path(__file__).with_name("templates") / "truck_chest.png").convert("L"))
    except OSError:
        return []
    W, H = img.size
    sx = W / 1280
    if abs(sx - 1) > 0.02:
        tpl = cv2.resize(tpl, (round(tpl.shape[1] * sx), round(tpl.shape[0] * sx)))
    y0, y1 = int(0.1 * H), int(0.85 * H)
    g = np.asarray(img.convert("L").crop((0, y0, W, y1)))
    res = cv2.matchTemplate(g, tpl, cv2.TM_CCOEFF_NORMED)
    out = []
    for _ in range(4):
        _, best, _, at = cv2.minMaxLoc(res)
        if best < 0.75:
            break
        out.append((at[0] + tpl.shape[1] / 2, y0 + at[1] + tpl.shape[0] / 2))
        cv2.rectangle(res, (at[0] - tpl.shape[1], at[1] - tpl.shape[0]),
                      (at[0] + tpl.shape[1], at[1] + tpl.shape[0]), -1, -1)
    return out


def plus_slots(img) -> list[tuple[float, float]]:
    """My Truck: the green "+" of free slots."""
    import cv2
    import numpy as np
    W, H = img.size
    sx = W / 1280
    hsv = cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2HSV)
    m = ((hsv[..., 0] >= 45) & (hsv[..., 0] <= 75) & (hsv[..., 1] > 120) & (hsv[..., 2] > 150)).astype(np.uint8)
    m[: int(0.08 * H)] = 0
    m[int(0.89 * H):] = 0
    n, _, st, cents = cv2.connectedComponentsWithStats(m, 8)
    return sorted(((float(cents[i][0]), float(cents[i][1])) for i in range(1, n)
                   if 15 * sx <= st[i, 2] <= 30 * sx and 15 * sx <= st[i, 3] <= 30 * sx and st[i, 4] > 120 * sx * sx),
                  key=lambda p: p[1])


def my_card_tier(img) -> str:
    """My Truck send card: the big letter top-right (operator 02.12) by its colour:
    S gold, A purple, B blue, C green, D white. Falls back to the reward band colour."""
    import cv2
    import numpy as np
    W, H = img.size
    a = np.asarray(img.convert("RGB").crop((int(0.562 * W), int(0.195 * H), int(0.61 * W), int(0.325 * H))))
    hsv = cv2.cvtColor(a, cv2.COLOR_RGB2HSV).reshape(-1, 3).astype(int)
    sat = hsv[(hsv[:, 1] > 110) & (hsv[:, 2] > 150)]
    if len(sat) >= 0.08 * len(hsv):
        h = float(np.median(sat[:, 0]))
        if 12 <= h <= 38:
            return "S"
        if 40 <= h <= 82:
            return "C"
        if 85 <= h <= 128:
            return "B"
        if 130 <= h <= 170:
            return "A"
    elif ((hsv[:, 1] < 40) & (hsv[:, 2] > 215)).mean() > 0.15:
        return "D"
    # the old way: the reward band
    b = np.asarray(img.convert("RGB").crop((int(0.406 * W), int(0.542 * H), int(0.594 * W), int(0.597 * H)))).astype(int)
    r, g, bl = b.reshape(-1, 3).mean(0)
    if r - bl > 60 and g > 140:
        return "S"
    if r > bl and bl > g + 10:
        return "A"
    return "?"


def my_has_fragment(img) -> bool:
    """My Truck send card: a gold "S" fragment among the rewards (operator: very good)."""
    import cv2
    import numpy as np
    try:
        tpl = np.asarray(Image.open(Path(__file__).with_name("templates") / "my_fragment.png").convert("L"))
    except OSError:
        return False
    W, H = img.size
    sx = W / 1280
    if abs(sx - 1) > 0.02:
        tpl = cv2.resize(tpl, (round(tpl.shape[1] * sx), round(tpl.shape[0] * sx)))
    g = np.asarray(img.convert("L").crop((int(0.38 * W), int(0.5 * H), int(0.64 * W), int(0.68 * H))))
    if g.shape[0] < tpl.shape[0] or g.shape[1] < tpl.shape[1]:
        return False
    return float(cv2.minMaxLoc(cv2.matchTemplate(g, tpl, cv2.TM_CCOEFF_NORMED))[1]) >= 0.8



def tips_kind(words) -> str | None:
    """Which window is over the My Truck card: "diamonds" (a refresh that costs diamonds),
    "fragment" (Orange Hero Fragment, refresh anyway?), "quality" (high quality, refresh anyway?)
    or None (no window -- the card itself)."""
    keys = [_norm(w.text) for w in words]
    joined = "".join(keys)
    if any(k.startswith("diamond") for k in keys):
        return "diamonds"
    if "fragment" in joined or "orangehero" in joined:
        return "fragment"
    if "quality" in joined or "anyway" in joined or "remindme" in joined:
        return "quality"
    return None


def tips_checkbox(words, width: int):
    """The "Don't remind me today." tick box: just left of its "Don't"."""
    d = next((w for w in words if _norm(w.text) in ("dont", "don")), None)
    if d is None:
        return None
    return (d.x - 14 * width / 1280, d.cy)


def trucks_on_road(img) -> int:
    """My Truck: the own trucks driving on the road (coloured bodies on the grey asphalt;
    15.12: 3 on the road and the 4th lane locked)."""
    import cv2
    import numpy as np
    a = np.asarray(img.convert("RGB"))
    H, W = a.shape[:2]
    hsv = cv2.cvtColor(a[int(0.15 * H):int(0.75 * H)], cv2.COLOR_RGB2HSV)
    m = ((hsv[..., 1] > 90) & (hsv[..., 2] > 80)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, _, st, _ = cv2.connectedComponentsWithStats(m, 8)
    k = (W / 1280) ** 2
    return sum(1 for i in range(1, n) if 1200 * k <= st[i][4] <= 6000 * k and st[i][2] > st[i][3])

class Trucks:
    def __init__(self, routines, events, root: Path) -> None:
        self.r = routines
        self.ev = events                 # screen-reading helpers (_box, _panel_words) and the day state
        self.rules = load_rules(root)

    # -- small helpers -----------------------------------------------------------
    def _box(self, img, f, scale=3):
        W, H = img.size
        return self.ev._box(img, (f[0] * W, f[1] * H, f[2] * W, f[3] * H), scale)

    def _all(self, img):
        return self.ev._box(img, (0, 0, img.width, img.height), 1)

    def _at(self, img, f, what):
        return self.r._click(img, (f[0] * img.width, f[1] * img.height), what=what)

    def open_trucks(self) -> bool:
        from peva.hands.routines import Gatherer
        r = self.r
        if not Gatherer(r).to_map():
            r.log.append("trucki: nie doszłam na mapę")
            return False
        img = r.frame()
        if img is None:
            return False
        from peva.hands.routines import left_icon
        spot = left_icon(img, "truck")
        if spot is None:
            # the game hides the button once today's trucks are all done (operator): not an error
            r.log.append("trucki: przycisku nie ma — na dziś wszystko zrobione")
            return False
        r._click(img, spot, what="trucki")
        words = []
        for i in range(8):                       # the trucks screen can take a few seconds to load
            time.sleep(1.2)
            img = r.frame()
            words = self._all(img) if img is not None else []
            if img is not None and trucks_screen(words, img.height):
                return True
            if i == 3 and img is not None and r.scene() in ("MAPA", "BAZA"):
                # still the map: the tap was lost (09.12 03:47, after a truck popup) -- once more
                again = left_icon(img, "truck")
                if again is not None:
                    r._click(img, again, what="trucki (jeszcze raz)")
        r.log.append("trucki: ekran się nie otworzył")
        r.failure = (img, words, "trucki")
        return False

    def leave(self) -> None:
        r = self.r
        for _ in range(3):
            if r.scene() in ("MAPA", "BAZA"):
                break
            img = r.frame()
            if img is None:
                break
            self._at(img, LINEUP_BACK, "wyjście z trucków")
            time.sleep(1.2)
        # after a plunder the map shows the other state: back home, or later tasks
        # (Event Center tabs, gathering) work on the wrong server
        from peva.hands.bounty import home_view, to_home_base
        home_view(r)
        to_home_base(r)
        r.back_to_chat()

    @staticmethod
    def _ticked(img) -> bool:
        import numpy as np
        W, H = img.size
        sx = W / 1280
        x, y = HIDE_BOX[0] * W, HIDE_BOX[1] * H
        a = np.asarray(img.convert("RGB").crop((int(x - 12 * sx), int(y - 9 * sx), int(x + 12 * sx),
                                                int(y + 9 * sx)))).astype(int)
        return a.size > 0 and ((a[..., 1] > a[..., 0] + 40) & (a[..., 1] > 120)).mean() > 0.12

    def hide_own_state(self, img) -> bool:
        """The game's "Hide trucks of this State" must be ticked (green)."""
        if self._ticked(img):
            return True
        self._at(img, HIDE_BOX, "„Hide trucks of this State”")
        time.sleep(1.0)
        img2 = self.r.frame()
        return img2 is not None and self._ticked(img2)

    # -- plunder -------------------------------------------------------------------------
    def plunder(self, limit: int) -> int:
        """Up to `limit` plunders of gold trucks that pass every rule."""
        r = self.r
        done = 0
        svs = self.rules.get("svs_enemy_state")
        for _round in range(3):                           # the list, then up to 2 refreshed lists
            img = r.frame()
            if img is None:
                return done
            if not self.hide_own_state(img):
                r.log.append("plądrowanie: nie umiem zaznaczyć „Hide trucks of this State” — nic nie atakuję")
                return done
            today = plunders_today(self._box(img, (0, 0, 0.25, 0.08), 2))
            if today is not None and today >= 4:
                r.log.append("plądrowanie: dziś już 4/4")
                return done
            if today is not None:                          # the game's own count decides (09.12: it was
                r.log.append(f"plądrowanie: dziś {today}/4")   # 4/4 and the bot went on looking)
                limit = min(limit, done + 4 - today)
            tried = 0
            last = _round == 2
            for frag_only in ((True, False) if last else (True,)):
              seen: set = set()
              while done < limit:
                  img = r.frame()
                  if img is None:
                      return done
                  spots = [p for p in gold_trucks(img) if (round(p[0] / 25), round(p[1] / 25)) not in seen]
                  if not spots:
                      break
                  spot = spots[0]
                  seen.add((round(spot[0] / 25), round(spot[1] / 25)))
                  tried += 1
                  r._click(img, spot, what="złoty truck")
                  time.sleep(1.2)
                  card = r.frame()
                  if card is None or not is_s_card(card):
                      continue
                  # gold fragments first: a card without them waits for the last list
                  if frag_only and not has_fragment(card):
                      continue
                  if not frag_only and has_fragment(card):
                      continue                        # already tried in the fragments pass
                  cstate, ident = self.card_state(card)
                  sstate = self.share_state(card)
                  # the Share link is the sure one (the operator's way); the card's small text must
                  # not disagree with it. Nothing readable = no attack.
                  state = sstate if sstate is not None else cstate
                  if sstate is not None and cstate is not None and sstate != cstate:
                      state = None
                  card = r.frame() or card
                  enemy = power_of(" ".join(w.text for w in self._box(card, CARD_POWER)))
                  if not allowed_state(state, svs):
                      r.log.append(f"truck S stanu {state or '?'} — pomijam" + (" (SvS)" if svs else ""))
                      continue
                  if self._attack(card, state, enemy):
                      done += 1
                  # won, lost or withdrawn: the map is showing now -> back to the trucks list,
                  # the trucks already tried stay skipped
                  if not self.open_trucks():
                      return done
                  time.sleep(0.8)
                  img = r.frame()
                  now = plunders_today(self._box(img, (0, 0, 0.25, 0.08), 2)) if img is not None else None
                  if now is not None and now >= 4:
                      r.log.append("plądrowanie: dziś już 4/4")
                      return done
            if tried == 0 or done >= limit:
                break
            img = r.frame()
            if img is None:
                break
            self._at(img, REFRESH_LIST, "nowa lista trucków")
            time.sleep(2.0)
        return done

    def share_state(self, card) -> int | None:
        """Card "Share" -> copy the link -> clipboard "[TAG]nick [#:769 X:.. Y:..]" -> 769.
        The operator's clipboard is put back; the Share window closed with its X."""
        r = self.r
        self._at(card, SHARE_BTN, "Share (truck)")
        time.sleep(1.2)
        img = r.frame()
        if img is None:
            return None
        got = None
        old = r.v.clip.get_text()
        self._at(img, SHARE_COPY, "kopiuj link trucka")
        time.sleep(0.8)
        got = state_of(r.v.clip.get_text() or "")
        if old is not None:
            r.v.clip.set_text(old)
        if got is None:                                    # the link line itself, read
            got = state_of(" ".join(w.text for w in self._box(img, (0.38, 0.25, 0.62, 0.30), 2)))
        self._at(img, SHARE_CLOSE, "zamknięcie Share")
        time.sleep(1.0)
        return got

    def card_state(self, card) -> tuple[int | None, str]:
        """"#769 Lv.25[KHOX]gnaas" on the card: small grey text on orange, so read at
        x2 (x3 often reads nothing), then x1, then x3; "769 Lv" without the "#" too."""
        text = ""
        for sc in (2, 1, 3):
            text = " ".join(w.text for w in self._box(card, CARD_ID, sc))
            st = state_of(text)
            if st is None:
                m = re.search(r"(?<![0-9])([0-9Oo]{3})\s*[Ll][vV]", text)
                st = int(m.group(1).replace("O", "0").replace("o", "0")) if m else None
            if st is not None:
                return st, text
        return None, text

    def swords(self, img, retry: bool = False):
        """The map popup's swords: above the "Plunder" label under the truck, or below the
        popup's "Details" button; the fixed spot only when neither is read."""
        W, H = img.size
        s = W / 1280
        words = self.ev._box(img, (0.3 * W, 0.25 * H, 0.7 * W, 0.75 * H), 2)
        lab = [w for w in words if _norm(w.text).startswith("plunder") and w.cy > 0.45 * H]
        if lab:
            w = min(lab, key=lambda w: abs(w.cx - 0.5 * W))
            return (w.cx, w.cy - 20 * s)
        det = [w for w in words if _norm(w.text).startswith("details")]
        if det:
            return (det[0].cx, det[0].cy + 137 * s)
        if retry:
            return None                         # popup gone: no blind tap on the map
        return (MAP_PLUNDER[0] * W, MAP_PLUNDER[1] * H)

    def _fight_visible(self, img) -> bool:
        return any(_norm(w.text).startswith("fight")
                   for w in self.ev._box(img, (0.4 * img.width, 0.9 * img.height, 0.7 * img.width, img.height), 2))

    def _attack(self, card, state: int, enemy: float | None) -> bool:
        r = self.r
        self._at(card, PLUNDER_BTN, f"Plunder! (#{state})")
        time.sleep(1.2)
        # the map popup over the truck: "Owner #771 [ECLI]" (top of the popup, ~13 % down);
        # looked for a few times -- 09.12 03:47 a single look after 2.5 s found it gone
        img, words, owner = None, [], None
        for _ in range(5):
            img = r.frame()
            if img is None:
                return False
            words = self.ev._box(img, (0.35 * img.width, 0.06 * img.height, 0.65 * img.width, 0.5 * img.height), 2)
            owner = state_of(" ".join(w.text for w in words))
            if owner is not None:
                break
            time.sleep(0.6)
        # and the map's own label top-left: "State #771"
        from peva.hands.bounty import map_state
        shown = map_state(self.ev._box(img, (0, 0.1 * img.height, 0.2 * img.width, 0.2 * img.height), 2))
        if shown is not None and shown != state:
            owner = None
        if owner != state:
            r.log.append(f"po „Plunder!” właściciel to {owner or '?'}, nie #{state} — nie atakuję")
            r.failure = (img, words, "plądrowanie — właściciel")
            return False
        spot = self.swords(img)
        r._click(img, spot, what="miecze „Plunder”")
        time.sleep(2.0)
        img = r.frame()
        if img is None:
            return False
        if not self._fight_visible(img):
            # the truck drove on and the tap missed (09.12 02:31): once more where the swords are now
            spot = self.swords(img, retry=True)
            if spot is not None:
                r._click(img, spot, what="miecze „Plunder” (jeszcze raz)")
                time.sleep(2.0)
                img = r.frame()
                if img is None:
                    return False
        top = self.ev._box(img, (0.3 * img.width, 0, 0.7 * img.width, 0.13 * img.height), 2)
        powers = sorted(((w.cx, power_of(w.text)) for w in top if power_of(w.text)), key=lambda p: p[0])
        fight = [w for w in self.ev._box(img, (0.4 * img.width, 0.9 * img.height, 0.7 * img.width, img.height), 2)
                 if _norm(w.text).startswith("fight")]
        if not fight:
            r.log.append("plądrowanie: nie widzę „Fight”")
            r.failure = (img, top, "plądrowanie — skład")
            return False
        ours = powers[0][1] if len(powers) >= 2 else None
        them = powers[-1][1] if len(powers) >= 2 else enemy
        if ours:                                           # remember our line-up's power for the
            self.ev.s.d["our_power"] = ours                # times it is not readable
            self.ev.s.save()
        else:
            ours = self.ev.s.d.get("our_power")
        if not ours or not them or them > POWER_RATIO * ours:
            r.log.append(f"plądrowanie: za silny albo nieczytelny ({them} vs nasze {ours}) — wycofuję")
            self._at(img, LINEUP_BACK, "wstecz")
            time.sleep(1.0)
            return False
        r._click(img, (fight[0].cx, fight[0].cy), what="Fight")
        skips = 0
        for _ in range(20):                               # the battle; skip when the button shows
            time.sleep(1.5)
            img = r.frame()
            if img is None:
                return True
            words = self._all(img)
            c = next((w for w in words if "ontinu" in w.text.lower()), None)
            spot = (c.cx, c.cy) if c is not None else continue_button(img)
            if spot is not None:
                won = any(_norm(w.text).startswith(("victory", "viror", "victor")) for w in words)
                r._click(img, spot, what="Continue")
                r.log.append(f"plądrowanie #{state}: " + ("zwycięstwo" if won else "koniec walki"))
                time.sleep(1.5)
                return True
            if skips < 2:                                 # skip the battle once (a second try if it
                self._at(img, SKIP, "pomiń walkę")       # did not take), never again: no spam clicks
                skips += 1
        r.log.append("plądrowanie: walka nie skończyła się w czasie")
        return True

    # -- my trucks ------------------------------------------------------------------------
    def claim_ready(self) -> int:
        """My Truck: open each finished truck's chest -> Congratulations (tap) ->
        Details back arrow. As the operator."""
        r = self.r
        got = 0
        for _ in range(4):
            img = r.frame()
            if img is None:
                break
            chests = ready_chests(img)
            if not chests:
                break
            r._click(img, chests[0], what="skrzynka ukończonego trucka")
            time.sleep(2.0)
            img = r.frame()
            if img is None:
                break
            self._at(img, CHEST_CLOSE, "zamknięcie nagrody")
            time.sleep(1.5)
            img = r.frame()
            if img is None:
                break
            self._at(img, DETAILS_BACK, "wyjście z Details")
            time.sleep(1.5)
            got += 1
        if got:
            r.log.append(f"My Truck: odebrane nagrody {got}")
        self.claimed = got
        return got

    def send_mine(self, want_s: bool) -> int:
        r = self.r
        img = r.frame()
        if img is None:
            return 0
        self._at(img, MY_TAB, "My Truck")
        time.sleep(1.5)
        self.claim_ready()
        sent = 0
        for _ in range(4):
            img = r.frame()
            if img is None:
                break
            count = self.read_trade_count(img)
            if count is not None:
                r.log.append(f"My Truck: dziś {count}/4")
            if count is not None and count >= 4:
                r.log.append("My Truck: dziś już 4/4")
                break
            slots = plus_slots(img)
            if not slots:
                if count is not None and count < 4 and sent == 0:
                    on_road = trucks_on_road(img)
                    if on_road:
                        # 15.12: 3 trucks on the road, the 4th lane locked -- waiting is right, no failure
                        r.log.append(f"My Truck: {count}/4, {on_road} w drodze, wolnego miejsca brak — czekam na powrót")
                    else:
                        # 03.12: 3/4 all afternoon and no word why -- keep the screen
                        r.log.append(f"My Truck: {count}/4, ale nie widzę wolnego „+” (trucki w drodze?)")
                        r.failure = r.failure or (img, [], "My Truck — brak +")
                break
            r._click(img, slots[0], what="wolne miejsce na truck")
            time.sleep(1.5)
            img = r.frame()
            if img is None or not self.send_card(img):
                # not the send card (e.g. a green truck on the road taken for a "+"):
                # no refresh / Go clicks on an unknown window
                r.log.append("My Truck: karta wysyłki się nie otworzyła — nic nie klikam")
                r.failure = (img, [], "My Truck — karta")
                if img is not None:
                    r._back_out(1)
                break
            # gold days want S (operator 02.12: an A truck with a fragment is not enough);
            # other days at least B -- more resources and diamonds (operator 09.12)
            goal = "S" if want_s else "B"
            for _ in range(REFRESH_MAX):
                img = r.frame()
                if img is None:
                    break
                cur = my_card_tier(img)
                if TIER_RANK.get(cur, -1) >= TIER_RANK[goal]:
                    break
                if not want_s and cur not in TIER_RANK:
                    r.log.append("My Truck: rangi nie odczytałam — nie odświeżam, wysyłam")
                    break
                # "397/1" above the refresh button: x2 (x3 reads nothing), then x1
                # (its own name: `count` is today's trade count, compared after Go -- 09.12 a list
                # here made that comparison fail on every gold day)
                contracts = []
                for sc in (2, 1):
                    contracts = [w for w in self._box(img, (0.56, 0.42, 0.66, 0.47), sc)
                                 if re.search(r"\d+\s*/\s*1", w.text)]
                    if contracts:
                        break
                left = int(re.search(r"(\d+)\s*/", contracts[0].text).group(1)) if contracts else None
                # not read: refresh anyway -- with no contracts the game asks for diamonds,
                # and that is cancelled just below
                if left is not None and left < 1:
                    r.log.append("My Truck: brak Trade Contract — nie odświeżam (dalej byłyby diamenty)")
                    break
                self._at(img, MY_REFRESH, "odśwież ładunek (Trade Contract)")
                time.sleep(1.2)
                stop = self.refresh_tips(cur)
                if stop:
                    r.log.append(stop)
                    break
            img = r.frame()
            if img is None:
                break
            if want_s and my_card_tier(img) != "S":
                # gold day (Wednesday, Saturday): only an S truck goes (operator 09.12 -- like the
                # gold bounty). Not S after the refreshes: it waits for the next visit (1 h).
                r.log.append(f"My Truck: dzień złotych — truck {my_card_tier(img) or '?'}, nie S — nie wysyłam, "
                             "spróbuję przy następnej wizycie")
                r._back_out(1)
                break
            tier = my_card_tier(img) + (" + fragment" if my_has_fragment(img) else "")
            go = next((w for w in self.ev._panel_words(img) if _norm(w.text) == "go" and w.cy > 0.75 * img.height),
                      None)
            r._click(img, (go.cx, go.cy) if go else (MY_GO[0] * img.width, MY_GO[1] * img.height),
                     what=f"Go (truck {tier})")
            time.sleep(1.5)
            img = r.frame()
            after = self.read_trade_count(img) if img is not None else None
            if img is not None and self.send_card(img):
                r.log.append("My Truck: po Go karta dalej otwarta — truck nie wyjechał")
                r.failure = (img, [], "My Truck — po Go")
                r._back_out(1)
                break
            if count is not None and after is not None and after <= count:
                r.log.append(f"My Truck: licznik się nie zmienił ({after}/4) — truck nie wyjechał")
                break
            sent += 1
            r.log.append(f"wysłany truck: {tier}" + (f" (dziś {after}/4)" if after is not None else ""))
        return sent

    def refresh_tips(self, cur: str) -> str | None:
        """After Refresh the game can ask "Refresh anyway?" -- first "Current truck rewards include
        Universal Orange Hero Fragment", then right after it "The current truck is of high quality"
        (operator recording 17.12 01:32). 17.12 01:29 the second one was taken for the first with an
        unreadable rank (its letter is dimmed under the window) -> Cancel, and the gold-day truck
        stayed A. Now: `cur` is the rank read before the tap; each window gets "Don't remind me
        today" ticked (as the operator does) and Confirm, until no window is left.
        Returns why refreshing must stop, or None (refreshed)."""
        r = self.r
        for _ in range(3):
            img = r.frame()
            if img is None:
                return "My Truck: po odświeżeniu brak obrazu"
            words = self.ev._panel_words(img)
            kind = tips_kind(words)
            if kind is None:
                return None
            if kind == "diamonds":
                c = next((w for w in words if _norm(w.text) == "cancel"), None)
                r._click(img, (c.cx, c.cy) if c else (TIPS_CANCEL[0] * img.width, TIPS_CANCEL[1] * img.height),
                         what="Cancel (diamenty)")
                return "My Truck: gra chciała diamentów — przerwane"
            if cur not in ("A", "B", "C", "D"):
                c = next((w for w in words if _norm(w.text) == "cancel"), None)
                r._click(img, (c.cx, c.cy) if c else (TIPS_CANCEL[0] * img.width, TIPS_CANCEL[1] * img.height),
                         what="Cancel (ranga nieodczytana — nie odświeżam)")
                time.sleep(1.0)
                return "My Truck: pytanie „Refresh anyway?”, rangi nie odczytałam — Cancel, zostaje ten truck"
            box = tips_checkbox(words, img.width)
            if box is not None:
                r._click(img, box, what="✔ Don't remind me today")
                time.sleep(0.4)
            c = next((w for w in words if _norm(w.text).startswith(CONFIRM_KEYS)), None)
            r._click(img, (c.cx, c.cy) if c else (TIPS_CONFIRM[0] * img.width, TIPS_CONFIRM[1] * img.height),
                     what=f"Confirm (truck {cur}, {'fragment' if kind == 'fragment' else 'wysoka jakość'} — szukam lepszego)")
            time.sleep(1.2)
        return "My Truck: okno „Refresh anyway?” nie znika"

    def read_trade_count(self, img):
        """Today's Trade Count: 3/4 (top-left): x2, then x1."""
        for sc in (2, 1):
            words = self._box(img, (0, 0, 0.25, 0.08), sc)
            c = trade_count(words)
            if c is None:
                m = re.search(r"([0-4])\s*/\s*4", " ".join(w.text for w in words))
                c = int(m.group(1)) if m else None
            if c is not None:
                return c
        return None

    def send_card(self, img) -> bool:
        """The truck send card is open: its contract counter 397/1 above Refresh, or its
        bottom Go together with its texts."""
        for sc in (2, 1):
            if any(re.search(r"\d+\s*/\s*1\b", w.text) for w in self._box(img, (0.56, 0.42, 0.66, 0.47), sc)):
                return True
        words = self.ev._panel_words(img)
        keys = {_norm(w.text) for w in words}
        # the card's own lines: "Arrival Time", "Trade Escorts", "No unit losses while escorting trucks!"
        # (its refresh may say "Free this time" instead of "397/1"; "Go" is often not read)
        if any(k.startswith(("arrival", "escort")) for k in keys):
            return True
        return any(_norm(w.text) == "go" and w.cy > 0.75 * img.height for w in words) and \
            any(k.startswith(("refresh", "contract", "trade", "reward")) for k in keys)


def run(routines, events, root: Path, plunder_limit: int = 4) -> str:
    """One visit: plunder what the rules allow, then send own trucks. Ends in the chat."""
    from peva.hands.events import game_now
    t = Trucks(routines, events, root)
    got, sent = 0, 0
    try:
        if not t.open_trucks():
            return "trucki: nie otworzyłam"
        if plunder_limit > 0:
            got = t.plunder(plunder_limit)
        else:
            routines.log.append("plądrowanie: dziś już 4/4 (z planu) — nie szukam")
        want_s = game_now(events.s.d.get("offset_h", -2)).weekday() in S_DAYS
        sent = t.send_mine(want_s)
        return f"trucki: splądrowane {got}, odebrane własne {getattr(t, 'claimed', 0)}, wysłane własne {sent}" + (" (dzień złotych — odświeżane do S)" if want_s else "")
    finally:
        t.leave()
