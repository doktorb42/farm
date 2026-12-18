"""Daily events, learned from the operator's recordings (diagnostics/record_*):

  Boomer rallies (Danger Lurks: "Launch 5 rallies"):
      map -> magnifier -> Boomer (level left as the operator set it) -> Search
      -> the found Boomer's "Team Up" -> rally window (squad 1, the strongest -
      there is no other choice for this) -> March. Wait until squad 1 is home.
  Auto Team-Up (after the 5 rallies, refreshed every few hours):
      Event Center -> Danger Lurks -> "Auto Teaming Up" -> "Activate" (never
      the red "Off"; nothing clicked when "Activate" isn't read).
  Furylord (4 a day):
      Event Center -> Furylord -> GO -> "Attack" -> squad 1 -> March. The
      game's "collected all personal rewards ... Keep attacking?" -> Cancel
      and done for today. "New Record" -> Confirm.

The day is the game's: resets at 00:00 Apocalypse Time (= UTC-2, checked
against the clock the Furylord panel shows). Progress is kept in
peva_events.json (counts only).
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time
from pathlib import Path

from peva.hands.recover import popup_close
from peva.hands.routines import (
    DANGER, SQUAD_X, SQUAD_Y, Gatherer, _near_danger, has, march_button, selected_squad, sleeping,
    squad_busy,
)
from peva.hands.verify import _norm, back_button

RALLIES_PER_DAY = 5
FURY_PER_DAY = 4
CLAIM_AGAIN_S = 10 * 60             # after the last march: the task rewards looked at once more
AUTO_REFRESH_S = 6 * 3600          # Auto-Join lasts 12 h; refresh at half
GAME_UTC_OFFSET_H = -2              # Apocalypse Time 20:16 when Warsaw (UTC+1) showed 23:16
EVENT_CENTER = (0.978, 0.083)       # base/map: top-right "Event Center"
TEAM_UP = (0.5, 0.736)              # the searched Boomer's "Team Up" (screen centre, below the popup)
FIGHTS_WAIT_S = 5 * 60               # squad 1 out: rallies / Furylord looked at again this much later
FURY_ATTACK = (0.525, 0.569)        # the Furylord popup's "Attack" after GO
EVENT_BACK = (0.388, 0.948)         # Event Center: round back arrow bottom-left of the panel
TAP_OUTSIDE = (0.68, 0.2)           # closes the Tasks / Auto Team-Up windows
SHOP_BUTTON = (0.95, 0.022)         # base/map top-right: the diamond counter opens the shop (NOT its "+")
BATTLE_REWARDS = (0.051, 0.806)     # map, left column next to the magnifier: rally rewards chest (red badge)
VIP_BADGE = (0.017, 0.118)          # base/map top-left: the VIP level shield (red dot = something to take)
VIP_SHOP_TABS = ("Time-Limited", "VIP")
VIP_TAB_AT = {"Time-Limited": (0.444, 0.94), "VIP": (0.505, 0.94)}   # bottom strip of the VIP shop
FUEL_PER_DAY = 2                     # Time-Limited shop: buy (Zent / Free) until this many fuel cans a day   # VIP panel -> Shop: tabs whose "Free" items are taken
FREEBIES_DAILY = (0.605, 0.165)      # Daily Sale: "Daily Freebies" chest, top-right of the banner
FREEBIES_SUPPLY = (0.395, 0.219)     # Super Supplies: "Free Supply" chest, top-left
SHOP_TABS = ["Heroes Rally", "Extra Construction Queue", "Daily Sale", "Daily Must-Buy", "Weekly Deal",
             "Super Supplies"]
SHOP_WORDS = ("Daily", "Sale", "Supplies", "Heroes", "Rally", "Weekly", "Deal", "VIP", "Exclusives",
              "Freebies", "Bundle", "Limit", "Construction", "Must-Buy")
EVENT_ICONS = {"Tasks": (0.607, 0.055), "Rewards": (0.607, 0.208)}   # right column of an event panel
TAB_STEP = 0.064                    # Event Center bottom carousel: tab spacing (of the width)
EVENT_TABS = ["Zombie Siege", "The Tyrant", "Furylord", "Danger Lurks", "State Chronicles"]
EVENT_WORDS = ("Furylord", "Danger", "Lurks", "Tyrant", "Siege", "Chronicles", "Apocalypse", "Reward",
               "Preparedness", "Canyon", "Clash", "Survival", "Saga", "Calendar", "Medal", "Rival", "Event",
               "Mines", "Melee", "Detectable")   # 09.12: Event Center opened on Mines Melee = "not open"
MAX_SWIPES = 12
# squad column next to the window, from the "March" button: gather/attack window and the (taller) rally window
RALLY_SQUAD_OFFSET = {1: (164, -128), 2: (164, -88), 3: (164, -48)}


def game_now(offset_h: float = GAME_UTC_OFFSET_H) -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(hours=offset_h)


def apocalypse_time(words) -> dt.datetime | None:
    """"Apocalypse Time: 2026-11-24 20:16:40" as read on the Furylord panel."""
    text = " ".join(w.text for w in words)
    m = re.search(r"(\d{4}-\d{2}-\d{2})\s+(\d{1,2}:\d{2}:\d{2})", text)
    if not m:
        return None
    try:
        return dt.datetime.strptime(f"{m.group(1)} {m.group(2)}", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def offset_from(seen: dt.datetime) -> float:
    """Game clock vs UTC in whole hours (the clock on screen is a few seconds old)."""
    utc = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    return round((seen - utc).total_seconds() / 3600)


def rallies_launched(words) -> int | None:
    """Danger Lurks -> Tasks: "Launch 5 rallies" with "3/5" (the x/20, x/30 rows are "join")."""
    for w in words:
        m = re.fullmatch(r"([0-5Oo])\s*/\s*5", w.text.strip())
        if m:
            return int(m.group(1).replace("O", "0").replace("o", "0"))
    return None


def tech_attempts_left(words) -> int | None:
    """The tech window: "Attempts Left: Unlimited" (diamonds - never) and
    "Attempts Left: 4/20" (Zent). The x/20 one is the Zent donations left."""
    import re as _re
    text = " ".join(w.text for w in words)
    m = _re.search(r"(\d{1,2})\s*/\s*20\b", text)
    return int(m.group(1)) if m else None


class EventState:
    """Counts for the current game day, in a small JSON file."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.d = {}
        try:
            self.d = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.d = {}
        self.d.setdefault("offset_h", GAME_UTC_OFFSET_H)

    def today(self) -> str:
        return game_now(self.d["offset_h"]).strftime("%Y-%m-%d")

    def _day(self) -> dict:
        t = self.today()
        if self.d.get("day") != t:
            self.d.update(day=t, rallies=0, rally_done=False, fury=0, fury_done=False, shop_done=False, shop_tries=0,
                          vip_done=False, vip_ok=False, vip_shop_ok=False, vip_tries=0, fuel=0, tasks_claimed=False,
                          bounty_diamond_refreshes=0, bounty_plunders=0, checked={},
                          trucks_plunders=None, trucks_trade=None,
                          bounty_queue=None, bounty_assist=None, tech_left=None,
                          bounty_done=False, squad1_gathers=False, claim_again_at=0,
                          pre_reset_sweep=False, free_sale=False, free_supply=False, free_vip=False, free_vip_claimed=False,
                          free_treasure=False, free_gold=0)
            self.save()
        return self.d

    def get(self, key):
        return self._day().get(key)

    def add(self, key, n: int = 1) -> None:
        self._day()[key] = int(self._day().get(key) or 0) + n
        self.save()

    def set(self, key, value) -> None:
        self._day()[key] = value
        self.save()

    def save(self) -> None:
        try:
            self.path.write_text(json.dumps(self.d, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

    # what is left to do
    def rallies_left(self) -> int:
        return 0 if self.get("rally_done") else max(0, RALLIES_PER_DAY - int(self.get("rallies") or 0))

    def fury_day(self) -> bool:
        """No Furylord on Sundays (game day, operator 29.11)."""
        return game_now(self.d["offset_h"]).weekday() != 6

    def fury_left(self) -> int:
        if not self.fury_day():
            return 0
        return 0 if self.get("fury_done") else max(0, FURY_PER_DAY - int(self.get("fury") or 0))

    def fury_now(self) -> bool:
        """Furylord is on the map from 0, 6, 12, 18 o'clock game time for ~3 h."""
        return game_now(self.d["offset_h"]).hour % 6 < 3

    def auto_due(self, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        return self.rallies_left() == 0 and now - float(self.d.get("auto_at") or 0) >= AUTO_REFRESH_S

    def pending(self) -> bool:
        # squad 1 out: its fights wait (12.12 03:00-06:17: an events look every minute for 3 h)
        fights = (self.rallies_left() or (self.fury_left() and self.fury_now())) \
            and time.time() >= float(self.d.get("fights_wait_until") or 0)
        return bool(fights or self.auto_due()
                    or self.shop_left() or self.vip_left() or self.claim_again_due())

    def claim_again_due(self) -> bool:
        d = self._day()
        if "claim_again_at" not in d:          # a day begun before this check existed: once now
            return bool(int(d.get("fury") or 0) or int(d.get("rallies") or 0))
        t = d.get("claim_again_at")
        return bool(t) and time.time() >= float(t)

    def shop_left(self) -> bool:
        return not self.get("shop_done") and int(self.get("shop_tries") or 0) < 3

    def vip_left(self) -> bool:
        return not (self.get("vip_ok") and self.get("vip_shop_ok")) and int(self.get("vip_tries") or 0) < 4


def find_word(words, *keys, top: float = 0.0, bottom: float = 1e9):
    ks = [_norm(k) for k in keys]
    for w in words:
        # 17.12 Season 2: the title's info icon sticks to it ("①Danger Lurks") -- not a letter;
        # without this the Danger Lurks tab (the Boomer picture) was tapped for 40 s
        n = "".join(ch for ch in _norm(w.text) if ch.isascii())
        if top <= w.cy <= bottom and any((n.startswith(k) and len(n) <= len(k) + 3)
                                         or (len(n) >= 4 and k.startswith(n)) for k in ks):
            return w
    return None


def rewards_collected(words) -> bool:
    """Danger Lurks: "All today's task rewards are collected." (OCR: "An task rewards ue")."""
    if has(words, "collected"):
        return True
    for t in words:
        if _norm(t.text) != "task":
            continue
        line = [w for w in words if abs(w.cy - t.cy) < t.h]
        if any(_norm(w.text).startswith("reward") and w.x > t.x for w in line) and \
                any(_norm(w.text) in ("all", "an", "ail", "aii") and w.x < t.x for w in line):
            return True
    return False


def _yellow(px) -> bool:
    r, g, b = px[:3]
    return r > 200 and 130 < g < 220 and b < 110


def _red(px) -> bool:
    r, g, b = px[:3]
    return r > 150 and g < 130 and b < 130 and r - g > 60


def activate_button(img, words):
    """Auto Team-Up: the yellow "Activate" right of the red "Off" (OCR mangles
    "Activate", e.g. "Adtiüåte-"). Needs "Off" read on the left with red under
    it, and yellow under the spot clicked - never the red button."""
    import difflib
    rgb = img.convert("RGB")
    W, H = img.size
    sx = W / 1280
    off = next((w for w in words if _norm(w.text) == "off" and w.cy > 0.6 * H), None)
    if off is None:
        return None
    under = rgb.getpixel((int(off.cx), int(off.cy + 0.7 * off.h)))
    grey = max(under[:3]) - min(under[:3]) < 25 and 60 < under[0] < 200
    if not (_red(under) or grey):                  # "Off": red while on, grey while off (03.12)
        return None
    cand = [w for w in words if abs(w.cy - off.cy) < 2 * off.h and w.cx > off.cx + 80 * sx
            and difflib.SequenceMatcher(None, _norm(w.text), "activate").ratio() >= 0.4]
    x, y = (cand[0].cx, cand[0].cy) if cand else (off.cx + 150 * sx, off.cy)
    for dx in (0, 25 * sx, -25 * sx):              # a point of the button that is not white letters
        px = rgb.getpixel((int(x + dx), int(y + 10 * sx)))
        if _yellow(px):
            return x, y
    return None


def green_under(img, w) -> bool:
    """The button under a word is green (a "Claim" that can be taken; grey = not yet)."""
    import numpy as np
    sx = img.width / 1280
    a = np.asarray(img.convert("RGB").crop((int(w.x - 12 * sx), int(w.y - 6 * sx),
                                             int(w.x + w.w + 12 * sx), int(w.y + w.h + 6 * sx)))).astype(int)
    if a.size == 0:
        return False
    g = (a[..., 1] > a[..., 0] + 25) & (a[..., 1] > a[..., 2] + 25) & (a[..., 1] > 120)
    return g.mean() > 0.3


def red_badge(img, spot, r: int = 22) -> bool:
    """A red notification badge on the icon at `spot` (fractions): its upper-right part."""
    import numpy as np
    W, H = img.size
    sx = W / 1280
    x, y = int(spot[0] * W), int(spot[1] * H)
    a = np.asarray(img.convert("RGB").crop((x, max(0, y - int(r * sx)), x + int(r * sx), y)))
    if a.size == 0:
        return False
    red = (a[..., 0] > 200) & (a[..., 1] < 80) & (a[..., 2] < 80)
    return red.sum() >= 12 * sx * sx


def thumb_up(img):
    """Alliance Techs: the orange round thumbs-up badge on the recommended tech."""
    import cv2
    import numpy as np
    W, H = img.size
    sx = W / 1280
    a = np.asarray(img.convert("RGB"))
    x0, x1, y0, y1 = int(0.36 * W), int(0.64 * W), int(0.1 * H), int(0.9 * H)
    hsv = cv2.cvtColor(a[y0:y1, x0:x1], cv2.COLOR_RGB2HSV)
    m = ((hsv[..., 0] <= 30) & (hsv[..., 1] > 120) & (hsv[..., 2] > 150)).astype(np.uint8)
    n, _, st, cents = cv2.connectedComponentsWithStats(m, 8)
    hits = []
    for i in range(1, n):
        w, h, area = st[i, 2], st[i, 3], st[i, 4]
        if 18 * sx <= w <= 32 * sx and 18 * sx <= h <= 32 * sx and area > 0.55 * w * h:
            sub = a[y0 + st[i, 1]:y0 + st[i, 1] + h, x0 + st[i, 0]:x0 + st[i, 0] + w]
            yellow = (sub[..., 0] > 230) & (sub[..., 1] > 200) & (sub[..., 2] < 140)
            if yellow.mean() > 0.1:                        # the light thumb inside the orange ring
                hits.append((x0 + cents[i][0], y0 + cents[i][1]))
    return hits[0] if len(hits) == 1 else None


def zent_donate(img):
    """Tech window: the BLUE "Donate" (Zent) button, right half of the window.
    None when it is grey (attempts used up) or not there."""
    import cv2
    import numpy as np
    W, H = img.size
    sx = W / 1280
    a = np.asarray(img.convert("RGB"))
    x0, x1, y0, y1 = int(0.5 * W), int(0.64 * W), int(0.55 * H), int(0.9 * H)
    hsv = cv2.cvtColor(a[y0:y1, x0:x1], cv2.COLOR_RGB2HSV)
    m = ((hsv[..., 0] >= 95) & (hsv[..., 0] <= 120) & (hsv[..., 1] > 100) & (hsv[..., 2] > 140)).astype(np.uint8)
    n, _, st, cents = cv2.connectedComponentsWithStats(m, 8)
    for i in range(1, n):
        w, h, area = st[i, 2], st[i, 3], st[i, 4]
        if 100 * sx <= w <= 170 * sx and 28 * sx <= h <= 55 * sx and area > 0.6 * w * h:
            return x0 + cents[i][0], y0 + cents[i][1]
    return None


_ZENT_PRICE = re.compile(r"^\d{1,4}(?:[.,]\d)?[KkMm]$")


def price_text(text: str) -> str:
    """OCR of a price: "@24.OK" / "24,0 K" / "24.0k" -> "24.0K" (the coin icon, O for 0, spaces)."""
    t = re.sub(r"^[^0-9Oo]+", "", (text or "").replace(" ", ""))
    m = re.match(r"^([0-9Oo]{1,4}(?:[.,][0-9Oo])?)([KkMm])$", t)
    if not m:
        return t
    return m.group(1).replace("O", "0").replace("o", "0").replace(",", ".") + m.group(2).upper()


def merge_prices(words):
    """"24.0" + "K" read as two words on one line -> one word "24.0K" (09.12)."""
    from peva.hands.verify import Word
    out, used = [], set()
    ws = sorted(words, key=lambda w: (round(w.cy / 6), w.x))
    for i, w in enumerate(ws):
        if i in used:
            continue
        if re.fullmatch(r"[0-9Oo]{1,4}(?:[.,][0-9Oo])?", w.text.strip()) and i + 1 < len(ws):
            n = ws[i + 1]
            if n.text.strip() in ("K", "k", "M", "m") and abs(n.cy - w.cy) < 6 and 0 <= n.x - (w.x + w.w) < 10:
                used.add(i + 1)
                out.append(Word(w.text.strip() + n.text.strip(), w.x, w.y, n.x + n.w - w.x, max(w.h, n.h)))
                continue
        out.append(w)
    return out


def zent_price(img, w) -> bool:
    """A price read as "40.0K"/"1.2M" with no diamond icon left of it: paid in Zent.
    Diamond prices in these shops are plain numbers (40, 150) with a bluish gem."""
    import numpy as np
    if not _ZENT_PRICE.match(price_text(w.text)):
        return False
    sx = img.width / 1280
    x0, x1 = int(w.x - 32 * sx), int(w.x)
    a = np.asarray(img.convert("RGB").crop((max(0, x0), int(w.y - 4 * sx), max(1, x1), int(w.y + w.h + 4 * sx))))
    if a.size == 0:
        return False
    a = a.astype(int)
    gem = (a[..., 2] > 160) & (a[..., 2] > a[..., 0] + 10)
    return gem.mean() < 0.08


def zent_coins(img, top: float = 0.3) -> list[tuple[float, float]]:
    """The gold Zent coin next to a shop price (templates/zent_coin.png, operator 09.12): any
    amount ("24.0K", "1.5M"...). Only in the shop panel (not the resource bar at the top).
    Diamond prices have a blue gem -- they never match the coin."""
    import cv2
    import numpy as np
    from pathlib import Path as _P
    tpl = cv2.imread(str(_P(__file__).with_name("templates") / "zent_coin.png"))
    if tpl is None:
        return []
    W, H = img.size
    sx = W / 1280
    frame = cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR)
    x0, y0, x1, y1 = int(0.3 * W), int(top * H), int(0.7 * W), H
    area = frame[y0:y1, x0:x1]
    hits: list[tuple[float, float, float]] = []
    for k in (0.85, 0.95, 1.0, 1.05, 1.15):
        t = cv2.resize(tpl, (max(8, int(tpl.shape[1] * sx * k)), max(8, int(tpl.shape[0] * sx * k))))
        if t.shape[0] >= area.shape[0] or t.shape[1] >= area.shape[1]:
            continue
        res = cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED)
        ys, xs = np.where(res >= 0.72)
        for y, x in zip(ys, xs):
            cx, cy = x0 + x + t.shape[1] / 2, y0 + y + t.shape[0] / 2
            hits.append((float(res[y, x]), float(cx), float(cy)))
    out: list[tuple[float, float]] = []
    for score, cx, cy in sorted(hits, reverse=True):
        if all(abs(cx - a) > 18 * sx or abs(cy - b) > 18 * sx for a, b in out):
            patch = frame[int(cy - 5 * sx):int(cy + 5 * sx), int(cx - 5 * sx):int(cx + 5 * sx)].reshape(-1, 3)
            if patch.size and patch[:, 2].mean() > 150 and patch[:, 0].mean() < 120:     # gold, not blue
                out.append((cx, cy))
    return out


def fuel_can(img, price) -> bool:
    """The card above a price shows the red fuel can."""
    import numpy as np
    W, H = img.size
    sx = W / 1280
    box = (int(price.cx - 35 * sx), int(price.cy - 0.15 * H), int(price.cx + 35 * sx), int(price.cy - 0.04 * H))
    a = np.asarray(img.convert("RGB").crop(box)).astype(int)
    if a.size == 0:
        return False
    red = (a[..., 0] > 170) & (a[..., 1] < 90) & (a[..., 2] < 80)
    return red.mean() > 0.12


def tab_key(name: str) -> str:
    """The word a tab is recognised by (its most distinctive one)."""
    special = {"The Tyrant": "Tyrant", "Daily Sale": "Sale", "Daily Must-Buy": "Must-Buy",
               "Super Supplies": "Supplies", "Weekly Deal": "Weekly", "Heroes Rally": "Heroes",
               "Extra Construction Queue": "Construction"}
    return _norm(special.get(name, name.split()[0]))


def tab_order(name: str, order=None) -> int:
    order = order or EVENT_TABS
    return order.index(name) if name in order else -1


def visible_tabs(words, order=None) -> dict:
    """A bottom tab carousel (Event Center, shop): which known tabs are visible."""
    out = {}
    for name in order or EVENT_TABS:
        key = tab_key(name)
        for w in words:
            n = _norm(w.text)
            if len(n) >= 4 and (key.startswith(n) or n.startswith(key)):
                out[name] = w
    return out


def free_labels(img) -> list[tuple[float, float]]:
    """Shop cards whose price line says "Free" (white on gold; OCR often misses it).
    Template match below 40 % of the height (the green "Free" refresh is above)."""
    import cv2
    import numpy as np
    from pathlib import Path
    from PIL import Image
    try:
        tpl0 = np.asarray(Image.open(Path(__file__).with_name("templates") / "shop_free.png").convert("L"))
    except OSError:
        return []
    W, H = img.size
    x0, y0 = int(0.36 * W), int(0.4 * H)
    g = np.asarray(img.convert("L").crop((x0, y0, int(0.64 * W), H)))
    out = []
    for sc in (W / 1280 * f for f in (0.95, 1.0, 1.05)):
        tpl = cv2.resize(tpl0, (max(8, round(tpl0.shape[1] * sc)), max(8, round(tpl0.shape[0] * sc))))
        res = cv2.matchTemplate(g, tpl, cv2.TM_CCOEFF_NORMED)
        ys, xs = np.where(res >= 0.75)
        for yy, xx in zip(ys, xs):
            p = (x0 + xx + tpl.shape[1] / 2, y0 + yy + tpl.shape[0] / 2)
            if all(abs(p[0] - q[0]) > 20 or abs(p[1] - q[1]) > 20 for q in out):
                out.append(p)
    return sorted(out, key=lambda p: (p[1], p[0]))


def green_button(img, box) -> tuple[float, float] | None:
    """A green button (the shop's free "Refresh") inside box (fractions). Its centre or None."""
    import numpy as np
    W, H = img.size
    x0, y0, x1, y1 = int(box[0] * W), int(box[1] * H), int(box[2] * W), int(box[3] * H)
    a = np.asarray(img.convert("RGB").crop((x0, y0, x1, y1))).astype(int)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    m = (g > 140) & (g > r + 25) & (g > b + 50)
    if m.sum() < 0.04 * W * 0.02 * H:
        return None
    ys, xs = np.where(m)
    return x0 + float(np.median(xs)), y0 + float(np.median(ys))


class Events:
    def __init__(self, routines, state: EventState, max_actions: int = 3, wait_back: bool = True) -> None:
        self.r = routines
        self.g = Gatherer(routines)
        self.s = state
        self.max_actions = max_actions     # rallies + attacks per run: the chat must not wait too long
        self.shop_and_vip = True           # off when the farm's "free rewards" task does the shop + VIP
        self.home = True                   # squad 1 came back after the last march
        # False (the farm): after a march do not stand and wait for squad 1 -- other tasks
        # meanwhile, and a look again a minute later (operator 09.12)
        self.wait_back = wait_back
        self.away = False                  # squad 1 was out: fights left for a later look

    def glance_squad1(self) -> bool:
        """One look a moment after the march (a Furylord hit can be back at once)."""
        time.sleep(3)
        img = self.r.frame()
        if img is None:
            return False
        self._confirm_popups(img)
        home = self.squad1_home(img)
        self.away = not home
        return home

    # -- helpers --------------------------------------------------------------
    def _box(self, img, box, scale=2):
        return self.g._ocr_box(img, box, scale)

    def _panel_words(self, img):
        W, H = img.size
        words = self._box(img, (0.36 * W, 0, 0.64 * W, H))
        if len(words) < 3:
            # the enlarged read came back (nearly) empty: the plain full-screen read, panel part
            words += [w for w in self.r.v.ocr_words(img) if 0.36 * W <= w.cx <= 0.64 * W]
        return words

    def squad1_home(self, img) -> bool:
        """Squad 1 is home when its face in the right column has the "zz" (operator 09.12:
        look at the first face; free at once -> the next Furylord). A timer = out. With
        neither read, the column's own count "0/4" (nobody out) still says home."""
        W, H = img.size
        cy = SQUAD_Y[1] * H
        if sleeping(img, SQUAD_X * W, cy):
            return True
        if squad_busy(self._box(img, (0.955 * W, cy - 0.01 * H, W, cy + 0.045 * H))):
            return False
        top = self._box(img, (0.95 * W, cy - 0.09 * H, W, cy - 0.04 * H))
        return any(re.fullmatch(r"[0Oo]\s*/\s*[1-4]", w.text.strip()) for w in top)

    def wait_squad1(self, limit_s: float = 480) -> bool:
        """On the map: until squad 1 is home (its timer gone). Popups after
        the fight ("New Record") are confirmed on the way."""
        end = time.monotonic() + limit_s
        while time.monotonic() < end:
            time.sleep(3)                          # back = the next march at once (the "zz")
            img = self.r.frame()
            if img is None:
                return False
            self._confirm_popups(img)
            if self.squad1_home(img):
                return True
        self.r.log.append("oddział 1 nie wrócił w czasie")
        return False

    def _confirm_popups(self, img) -> None:
        words = self._panel_words(img)
        if has(words, "Record", "valiant", "Congratulation"):
            c = find_word(words, "Confirm")
            spot = (c.cx, c.cy) if c is not None else None
            if spot and not _near_danger(words, spot):
                self.r._click(img, spot, what="Confirm (New Record)")
                time.sleep(0.8)

    def _march(self) -> bool:
        """March window open: squad 1 must be the framed one, nothing costly near March."""
        r = self.r
        img = r.frame()
        m = self.g._march_word(img) if img is not None else None
        if m is None:
            r.log.append("nie ma okna marszu")
            r.failure = (img, [], "okno marszu (wydarzenie)")
            return False                    # no window to close: a tap on the map could open a tile instead
        W, H = img.size
        window = self._box(img, (0.35 * W, 0.25 * H, 0.65 * W, 0.85 * H))
        # the rally window is taller (wait-time boxes 1m/5m/10m/30m, "Equalize Units"): other squad layout
        rally = has(window, "Equalize", "10m", "30m", "Piece")
        # squad offsets are measured from the blue button's centre (the OCR label sits a few px higher)
        sel = selected_squad(img, march_button(img) or m, RALLY_SQUAD_OFFSET if rally else None)
        if sel != 1:
            r.log.append(f"zaznaczony oddział: {sel} — oczekiwałam 1, nie wysyłam")
            self.g._cancel_march(img)
            return False
        if _near_danger(window, (m.cx, m.cy), 120):
            r.log.append("przy March jest coś płatnego — nie klikam")
            self.g._cancel_march(img)
            return False
        r._click(img, (m.cx, m.cy), what="March")
        time.sleep(1.5)
        img = r.frame()
        if img is not None and any(_norm(w.text) in DANGER for w in self._panel_words(img)):
            # e.g. not enough stamina -> the game offers items / diamonds: close, stop for now
            r.log.append("po March gra coś proponuje (Use/Buy) — zamykam")
            x = popup_close(img)
            if x is not None:
                r._click(img, x, what="zamknięcie propozycji")
            return False
        return True

    # -- Boomer rally ---------------------------------------------------------
    def boomer_rally(self) -> bool:
        r = self.r
        img = r.frame()
        if img is None:
            return False
        if not self.squad1_home(img):
            r.log.append("oddział 1 jest poza bazą — rajd później")
            return False
        if not self.g.open_search():
            return False
        img = r.frame()
        words = self.g._bottom_words(img) if img is not None else []
        from farm import hunt
        if img is not None and hunt.season_carousel(img, words):
            # Season 2 (17.12): no Boomers in the search -- "Danger Lurks: Frostbanes are attacking
            # survivors"; the level the season's virus resistance allows (farm/season_creeps.json)
            if not hunt.pick_tile(r, self.g, ("frostbane", "frost", "frostban"), "Frostbane"):
                return False
            res = int(((self.s._day().get("season") or {}).get("resistance")) or 0)
            if res:
                lv = hunt.best_level(res, self.g._max_level(), "Frostbane")
                if lv is None:
                    r.log.append(f"Frostbane: żaden poziom nie pasuje do odporności {res}")
                    return False
                self.g._set_level(lv)
        elif not self.g._pick_type("Boomer"):
            return False
        img = r.frame()
        words = self.g._bottom_words(img) if img is not None else []
        search = next((w for w in words if _norm(w.text) == "search"), None)
        if search is None:
            r.log.append("nie widzę „Search”")
            r.failure = (img, words, "Boomer — Search")
            return False
        r._click(img, (search.cx, search.cy), what="Search")
        time.sleep(2.0)
        for attempt in range(2):
            img = r.frame()
            if img is None:
                return False
            if attempt and self.g._march_word(img) is not None:
                break                          # the first tap did open the rally window
            W, H = img.size
            words = self._box(img, (0.35 * W, 0.25 * H, 0.65 * W, 0.85 * H))
            if has(words, "Collectable", "Nearby"):
                r.log.append("Boomer: nic w pobliżu")
                return False
            t = find_word(words, "Team", top=0.6 * H)
            spot = (t.cx + t.w * 0.4, t.cy - 1.6 * t.h) if t is not None else (TEAM_UP[0] * W, TEAM_UP[1] * H)
            if t is None and not has(words, "Boomer", "Frostbane", "Recommended", "Kill"):
                r.log.append("nie widzę okienka Boomera po Search")
                r.failure = (img, words, "Boomer — okienko po Search")
                return False
            r._click(img, spot, what="Team Up")
            time.sleep(1.5)
            img = r.frame()
            if img is not None and self.g._march_word(img) is not None:
                break
        if not self._march():
            return False
        self.s.add("rallies")
        r.log.append(f"rajd na Boomera wysłany ({self.s.get('rallies')}/{RALLIES_PER_DAY})")
        self.home = self.wait_squad1() if self.wait_back else self.glance_squad1()
        return True

    # -- Event Center -----------------------------------------------------------
    def open_event(self, name: str) -> list | None:
        """Event Center -> the tab `name`. Returns the panel words, or None."""
        r = self.r
        r._dismiss_rewards()
        for attempt in range(2):
            img = r.frame()
            if img is None:
                return None
            words = self._panel_words(img)
            if has(words, "Recommended") or any(_norm(w.text) == "kill" for w in words):
                # a zombie's popup ("Kill Reward" -- its "Reward" is not the Event Center, 09.12 03:07):
                # a tap on the grass beside it closes it
                from peva.hands.routines import GRASS
                r._click(img, (GRASS[0] * img.width, GRASS[1] * img.height), what="zamknięcie okienka zombie")
                time.sleep(1.0)
                img = r.frame() or img
                words = self._panel_words(img)
            if not has(words, *EVENT_WORDS):
                x = popup_close(img)                     # a tile / monster popup left on the map first
                if x is not None:
                    r._click(img, x, what="zamknięcie okienka")
                    time.sleep(1.0)
                    img = r.frame() or img
                r._click(img, (EVENT_CENTER[0] * img.width, EVENT_CENTER[1] * img.height),
                         lambda w, h: True, "Event Center")
                time.sleep(2.0 if attempt == 0 else 3.0)
            n_log = len(r.log)
            got = self.find_tab(name, EVENT_TABS, EVENT_WORDS, "Event Center")
            if got is not None or attempt == 1:
                return got
            if r.scene() not in ("BAZA", "MAPA"):
                return None                              # something else is open: don't tap blindly
            # the tap was lost (the map was still loading, 02.12 23:11): try once more
            del r.log[n_log:]
            r.failure = None
            r.log.append("Event Center: pierwsze kliknięcie nie zadziałało — klikam jeszcze raz")
            time.sleep(1.5)
        return None

    def find_tab(self, name: str, order, ok_words, where: str) -> list | None:
        """In a window with a bottom tab carousel: swipe / click until the tab
        `name` is open (its title top-left). Returns the panel words, or None."""
        r = self.r
        title = tab_key(name) if name not in EVENT_TABS else _norm(name.split()[0])
        right = None                      # which way to look; decided by the tabs read, flipped at the end
        last_strip = None
        img, words = None, []
        for _ in range(MAX_SWIPES):
            img = r.frame()
            if img is None:
                return None
            W, H = img.size
            words = self._panel_words(img)
            c = next((w for w in words if _norm(w.text).startswith("congratulation")), None)
            if c is not None:                           # a reward window left over: a tap on its title closes it
                r._click(img, (c.cx, c.cy), what="zamknięcie „Congratulations”")
                time.sleep(1.0)
                continue
            if find_word(words, title, bottom=0.1 * H) is not None:
                return words
            strip = self._box(img, (0.36 * W, 0.92 * H, 0.64 * W, H))
            tabs = visible_tabs(strip, order)
            # open = its words AND its tab strip: the map also shows event words, e.g. the
            # "[HVAU]Lv.13 The Tyrant" rally marker (01.12: the map was swiped for hours)
            strip_ok = bool(tabs or visible_tabs(strip) or has(strip, *EVENT_WORDS)
                            or (strip and not any("[" in w.text or ":" in w.text for w in strip)))
            if not has(words, *ok_words) or not strip_ok:    # (the map's bottom = chat lines "[TAG]nick: …")
                r.log.append(f"{where} się nie otworzył")
                r.failure = (img, words, where)
                return None
            if name in tabs:
                w = tabs[name]
                r._click(img, (w.cx, w.cy - 0.02 * H), what=f"zakładka {name}")
                time.sleep(1.2)
                continue
            want = tab_order(name, order)
            if tabs:
                k, w = min(tabs.items(), key=lambda kv: abs(tab_order(kv[0], order) - want))
                x = w.cx + (want - tab_order(k, order)) * TAB_STEP * W
                if 0.38 * W <= x <= 0.62 * W:          # right next to a read tab, its own label unread
                    r._click(img, (x, 0.94 * H), what=f"zakładka {name} (obok {k})")
                    time.sleep(1.2)
                    continue
                right = want > tab_order(k, order)
            elif right is None:
                right = True                            # unknown tabs (Full Preparedness…): ours are further right
            text = " ".join(_norm(w.text) for w in strip)
            if last_strip is not None and text == last_strip:
                right = not right                       # the strip did not move: its end, look the other way
            last_strip = text
            # swipe the tab strip: content to the left shows what is on the right
            a, b = (0.58 * W, 0.94 * H), (0.42 * W, 0.94 * H)
            r._drag(img, a if right else b, b if right else a,
                    "przesuwanie paska zakładek " + ("w prawo" if right else "w lewo"))
            time.sleep(0.6)
        r.log.append(f"nie znalazłam zakładki {name}")
        r.failure = (img, words, f"{where} — {name}")
        return None

    def close_events(self) -> None:
        r = self.r
        for _ in range(3):
            if r.scene() in ("BAZA", "MAPA"):
                return
            img = r.frame()
            if img is None:
                return
            if not has(self._panel_words(img), *EVENT_WORDS):
                return
            spot = back_button(img, (int(0.37 * img.width), int(0.63 * img.width))) \
                or (EVENT_BACK[0] * img.width, EVENT_BACK[1] * img.height)
            r._click(img, spot, what="wyjście z wydarzeń")
            time.sleep(1.0)

    # -- Danger Lurks: status + Auto Team-Up ----------------------------------------
    def danger_status(self) -> bool | None:
        """True when Danger Lurks says all of today's task rewards are collected."""
        words = self.open_event("Danger Lurks")
        if words is None:
            return None
        return rewards_collected(words)

    def auto_team_up(self) -> bool:
        r = self.r
        words = self.open_event("Danger Lurks")
        if words is None:
            return False
        img = r.frame()
        W, H = img.size
        words = self._panel_words(img)
        b = find_word(words, "Teaming", "Auto", top=0.78 * H)
        spot = (b.cx, b.cy) if b is not None else (0.5 * W, 0.86 * H)
        r._click(img, spot, what="Auto Teaming Up")
        time.sleep(1.2)
        img = r.frame()
        words = self._panel_words(img) if img is not None else []
        act = activate_button(img, words) if img is not None else None
        if act is None or not has(words, "Join", "Options", "Boomer", "Auto-Join"):
            r.log.append("nie znalazłam pewnie „Activate” — nic nie klikam (obok jest „Off”)")
            r.failure = (img, words, "Auto Team-Up")
            if img is not None:
                r._click(img, (TAP_OUTSIDE[0] * W, TAP_OUTSIDE[1] * H), what="zamknięcie okna")
            return False
        r._click(img, act, what="Activate")
        time.sleep(1.0)
        img = r.frame()
        if img is not None and has(self._panel_words(img), "Activate", "Options"):
            r._click(img, (TAP_OUTSIDE[0] * W, TAP_OUTSIDE[1] * H), what="zamknięcie okna")
            time.sleep(0.8)
        self.s.d["auto_at"] = time.time()
        self.s.save()
        r.log.append("Auto Team-Up włączone/odświeżone")
        return True

    # -- Furylord ------------------------------------------------------------------
    def furylord(self) -> bool:
        r = self.r
        # squad 1 looked at on the map, BEFORE the Event Center: that window hides the squad
        # column, so a look there always said "not back" (09.12 04:06-04:12: Furylord 0/4)
        if r.scene() == "MAPA":
            img0 = r.frame()
            if img0 is not None:
                self.home = self.squad1_home(img0)
        if not self.home:
            r.log.append("Furylord: oddział 1 jeszcze nie wrócił — później")
            return False
        words = self.open_event("Furylord")
        if words is None:
            return False
        seen = apocalypse_time(words)
        if seen is not None:
            off = offset_from(seen)
            if off != self.s.d.get("offset_h") and -14 <= off <= 14:
                self.s.d["offset_h"] = off
                self.s.save()
        img = r.frame()
        W, H = img.size
        words = self._panel_words(img)
        leaves = find_word(words, "leaves")
        go = find_word(words, "GO", top=0.75 * H)
        active = leaves is not None or go is not None
        if has(words, "claimed"):
            # right after the reset the panel can still show yesterday's "claimed all" while Tallying:
            # believe it only while a Furylord is up (GO / "leaves in") or after own attacks today
            if active or int(self.s.get("fury") or 0) > 0:
                self.s.set("fury_done", True)
                r.log.append("Furylord: wszystkie nagrody na dziś odebrane")
            else:
                r.log.append("Furylord: napis „claimed” bez Furylorda na mapie — sprawdzę później")
            return False
        if not active:
            r.log.append("Furylorda teraz nie ma")
            return False
        if not self.home:
            r.log.append("Furylord: oddział 1 jeszcze nie wrócił — później")
            return False
        spot = (go.cx, go.cy) if go is not None else (0.5 * W, leaves.cy - 0.06 * H)
        r._click(img, spot, what="GO (Furylord)")
        time.sleep(2.5)
        img = r.frame()
        if img is None:
            return False
        words = self._box(img, (0.35 * W, 0.2 * H, 0.7 * W, 0.75 * H))
        a = find_word(words, "Attack")
        if a is None and not has(words, "Furylord", "Challenge"):
            # GO only centred the map on him (no popup): tap the monster itself
            r._click(img, (0.5 * W, 0.45 * H), what="Furylord (na mapie)")
            time.sleep(1.8)
            img = r.frame()
            if img is None:
                return False
            words = self._box(img, (0.35 * W, 0.2 * H, 0.7 * W, 0.75 * H))
            if has(words, "Select"):
                # several things on that spot: the Furylord line only
                from peva.hands.routines import select_lines
                line = next((ln for ln in select_lines(words) if "fury" in _norm(ln[0])), None)
                if line is None:
                    r.log.append("Furylord: w menu „Select” go nie ma")
                    return False
                r._click(img, line[1], what=f"Select: {line[0]}")
                time.sleep(1.8)
                img = r.frame()
                if img is None:
                    return False
                words = self._box(img, (0.35 * W, 0.2 * H, 0.7 * W, 0.75 * H))
            a = find_word(words, "Attack")
        spot = (a.cx, a.cy - 1.6 * a.h) if a is not None else (FURY_ATTACK[0] * W, FURY_ATTACK[1] * H)
        if a is None and not has(words, "Furylord", "Challenge"):
            r.log.append("po GO nie widzę Furylorda")
            r.failure = (img, words, "Furylord po GO")
            return False
        r._click(img, spot, what="Attack")
        time.sleep(1.5)
        img = r.frame()
        words = self._panel_words(img) if img is not None else []
        if has(words, "Tips") and has(words, "collected", "personal"):
            c = find_word(words, "Cancel")
            if c is not None:
                r._click(img, (c.cx, c.cy), what="Cancel (nagrody zebrane)")
            self.s.set("fury_done", True)
            r.log.append("Furylord: gra mówi, że nagrody na dziś zebrane")
            return False
        if not self._march():
            return False
        self.s.add("fury")
        r.log.append(f"atak na Furylorda ({self.s.get('fury')}/{FURY_PER_DAY})")
        self.home = self.wait_squad1() if self.wait_back else self.glance_squad1()
        return True

    # -- small free things -----------------------------------------------------------
    def battle_rewards(self) -> int:
        """Map: the rally-rewards chest next to the magnifier, only with its red
        badge -> "Battle Rewards" -> Claim All -> close."""
        from peva.hands.routines import claim_all
        r = self.r
        if r.scene() != "MAPA":
            return 0
        img = r.frame()
        if img is None or not red_badge(img, BATTLE_REWARDS):
            return 0
        W, H = img.size
        r._click(img, (BATTLE_REWARDS[0] * W, BATTLE_REWARDS[1] * H), what="nagrody z rajdów")
        time.sleep(1.2)
        img = r.frame()
        words = self._panel_words(img) if img is not None else []
        if not has(words, "Battle", "Target"):
            r.log.append("nie otworzyło się „Battle Rewards”")
            if img is not None:
                x = popup_close(img)
                if x is not None:
                    r._click(img, x, what="zamknięcie")
            return 0
        got = 0
        spot = claim_all(words, img.height)
        if spot is not None:
            r._click(img, spot, what="Claim All (Battle Rewards)")
            got = 1
            time.sleep(1.2)
            r._dismiss_rewards()
        img = r.frame()
        if img is not None and has(self._panel_words(img), "Battle", "Target"):
            x = popup_close(img)
            if x is not None:
                r._click(img, x, what="zamknięcie Battle Rewards")
        r.log.append("nagrody z rajdów odebrane" if got else "Battle Rewards: nie ma „Claim All”")
        return got

    def shop_freebies(self) -> int | None:
        """Shop: the free daily chests only - "Daily Freebies" (Daily Sale) and
        "Free Supply" (Super Supplies). Nothing else in the shop is touched.
        Returns how many were taken, None when the shop could not be read."""
        r = self.r
        r._dismiss_rewards()                     # e.g. "New Record" left by the Furylord attack
        img = r.frame()
        if img is None:
            return None
        if not has(self._panel_words(img), *SHOP_WORDS):
            r._click(img, (SHOP_BUTTON[0] * img.width, SHOP_BUTTON[1] * img.height), what="sklep")
            time.sleep(2.0)
        got, seen = 0, 0
        try:
            # the free chest of each tab (fixed place, 1280x720 layout); taken only while its red dot shows
            for tab, spot_f in (("Daily Sale", FREEBIES_DAILY), ("Super Supplies", FREEBIES_SUPPLY)):
                words = self.find_tab(tab, SHOP_TABS, SHOP_WORDS, "Sklep")
                if words is None:
                    continue
                seen += 1
                time.sleep(0.8)
                img = r.frame()
                if img is None:
                    continue
                W, H = img.size
                spot = (spot_f[0] * W, spot_f[1] * H)
                if not red_badge(img, spot_f):
                    r.log.append(f"{tab}: darmowe już odebrane")
                    continue
                words = self._panel_words(img)
                if _near_danger(words, spot, 60):
                    r.log.append(f"{tab}: obok coś płatnego — nie klikam")
                    continue
                r._click(img, spot, what=f"darmowe: {tab}")
                time.sleep(1.5)
                r._dismiss_rewards()
                got += 1
            r.log.append(f"sklep: darmowe nagrody {got}")
            return got if seen else None
        finally:
            self.close_events()
            img = r.frame()
            if img is not None and has(self._panel_words(img), *SHOP_WORDS):
                spot = back_button(img, (int(0.37 * img.width), int(0.63 * img.width))) \
                    or (EVENT_BACK[0] * img.width, EVENT_BACK[1] * img.height)
                r._click(img, spot, what="wyjście ze sklepu")

    def vip_freebies(self) -> int | None:
        """VIP panel (the V shield top-left, only with its red dot): the daily
        "Claim" chest + "Daily Freebies" Claim; then its Shop: on the
        Time-Limited and VIP tabs the items marked "Free". Never a price in
        diamonds / US$ (_near_danger), never the "Refreshes Left ... Free" button.
        Returns how many were taken, None when the VIP panel could not be opened."""
        r = self.r
        img = r.frame()
        if img is None or r.scene() not in ("BAZA", "MAPA"):
            return None
        dot = red_badge(img, VIP_BADGE)
        if not dot and self.s.get("vip_shop_ok"):
            # chests taken, shop done; a later red dot (VIP points) is looked at every 15 min
            return None
        # no dot but the shop not done today: in anyway, for the Time-Limited fuel (Zent)
        self.s.add("vip_tries")
        W, H = img.size
        r._click(img, (VIP_BADGE[0] * W, VIP_BADGE[1] * H), what="VIP")
        time.sleep(1.5)
        got = 0
        try:
            img = r.frame()
            words = self._panel_words(img) if img is not None else []
            if not has(words, "VIP", "Exclusive", "Streak", "Buffs"):
                r.log.append("VIP: panel się nie otworzył")
                r.failure = (img, words, "VIP")
                return None
            for _ in range(3):                                   # chest "Claim", then "Daily Freebies" Claim
                img = r.frame()
                words = self._panel_words(img) if img is not None else []
                claims = [w for w in words if _norm(w.text) == "claim" and not _near_danger(words, (w.cx, w.cy), 60)]
                if not claims:
                    break
                w = claims[0]
                r._click(img, (w.cx, w.cy), what="VIP: Claim")
                time.sleep(1.5)
                r._dismiss_rewards()
                got += 1
            img = r.frame()
            words = self._panel_words(img) if img is not None else []
            shop = find_word(words, "Shop", bottom=0.35 * H)
            if shop is None:
                return got
            r._click(img, (shop.cx, shop.cy - 1.5 * shop.h), what="VIP: Shop")
            time.sleep(1.5)
            for tab in VIP_SHOP_TABS:
                img = r.frame()
                if img is None:
                    break
                strip = self._box(img, (0.3 * W, 0.9 * H, 0.75 * W, H))
                # "Time-Limited" is often read as one word: the whole name, then its first part,
                # then the tab's place in the strip (Time-Limited is the first tab, VIP the second)
                t = find_word(strip, tab) or find_word(strip, tab.split("-")[0])
                if t is not None:
                    spot = (t.cx, t.cy - 0.02 * H)
                elif tab in VIP_TAB_AT:
                    spot = (VIP_TAB_AT[tab][0] * W, VIP_TAB_AT[tab][1] * H)
                    r.log.append(f"sklep VIP: napisu {tab} nie odczytałam — klikam miejsce zakładki")
                else:
                    r.log.append(f"sklep VIP: nie widzę zakładki {tab}")
                    continue
                r._click(img, spot, what=f"sklep VIP: {tab}")
                time.sleep(1.2)
                if tab == "Time-Limited":
                    got += self._time_limited()
                    self.s.set("vip_shop_ok", True)      # done only once Time-Limited was gone through
                    continue
                for _ in range(4):
                    img = r.frame()
                    words = self._panel_words(img) if img is not None else []
                    free = [w for w in words if _norm(w.text) == "free" and w.cy > 0.3 * H
                            and not any(_norm(o.text).startswith("refresh") and abs(o.cy - w.cy) < 0.08 * H
                                        for o in words)
                            and not _near_danger(words, (w.cx, w.cy), 50)]
                    if not free:
                        break
                    r._click(img, (free[0].cx, free[0].cy), what=f"sklep VIP: Free ({tab})")
                    time.sleep(1.5)
                    img = r.frame()
                    after = self._panel_words(img) if img is not None else []
                    if any(_norm(w.text) in DANGER for w in after):
                        # a purchase question instead of a gift: close it and stop
                        r.log.append("sklep VIP: po „Free” gra pyta o zakup — zamykam")
                        x = popup_close(img)
                        if x is not None:
                            r._click(img, x, what="zamknięcie")
                        return got
                    r._dismiss_rewards()
                    got += 1
            return got
        finally:
            r.log.append(f"VIP: odebrano {got}")
            for _ in range(3):
                img = r.frame()
                if img is None or r.scene() in ("BAZA", "MAPA", "CZAT"):
                    break
                spot = back_button(img, (int(0.3 * img.width), int(0.7 * img.width))) or popup_close(img)
                if spot is None:
                    break
                r._click(img, spot, what="wyjście z VIP")
                time.sleep(1.0)

    def _time_limited(self) -> int:
        """VIP Shop -> Time-Limited: take "Free" cards and buy cards priced in
        Zent; while fewer than FUEL_PER_DAY fuel cans were had today, use the
        refresh only when it says "Free". A diamond question ("spend Diamonds")
        -> Cancel and stop. Diamond-priced cards are never pressed."""
        r = self.r
        got = 0
        for _ in range(FUEL_PER_DAY + 2):                     # pages: the first + free refreshes
            for _ in range(8):
                img = r.frame()
                if img is None:
                    return got
                W, H = img.size
                words = merge_prices(self._panel_words(img))
                if self._diamond_question(img, words):
                    return got
                cards = [w for w in words if w.cy > 0.4 * H and (_norm(w.text) == "free" or zent_price(img, w))
                         and not _near_danger(words, (w.cx, w.cy), 50)]
                from peva.hands.verify import Word
                # any Zent price by its gold coin (the amount differs: 24.0K, 1.5M ...), operator 09.12
                sxx = W / 1280
                for x, y in zent_coins(img, 0.4):
                    spot = (x + 22 * sxx, y)                 # the price next to the coin
                    if not _near_danger(words, spot, 50) and \
                            all(abs(c.cx - spot[0]) > 45 * sxx or abs(c.cy - y) > 20 * sxx for c in cards):
                        cards.append(Word("Zent", spot[0] - 12, y - 8, 24, 16))
                if not cards:
                    # "Free" (white on gold) is often not read: found by its look
                    cards = [Word("Free", x - 12, y - 8, 24, 16) for x, y in free_labels(img)
                             if not _near_danger(words, (x, y), 50)]
                if not cards:
                    if got == 0 and int(self.s.get("fuel") or 0) < FUEL_PER_DAY and r.failure is None:
                        # 02.12: nothing bought and no trace why -- keep the screen to see the prices
                        r.log.append("Time-Limited: nie widzę nic za darmo ani za Zent (zapisuję ekran)")
                        r.failure = (img, words, "Time-Limited — ceny")
                    break
                w = cards[0]
                can = fuel_can(img, w)
                r._click(img, (w.cx, w.cy), what=("baniak paliwa" if can else "przedmiot") +
                         (" (Free)" if _norm(w.text) == "free" else f" za Zent {w.text}"))
                time.sleep(1.5)
                img = r.frame()
                if img is not None and self._diamond_question(img, self._panel_words(img)):
                    return got
                if img is not None and _norm(w.text) != "free":
                    # a Zent purchase may ask first: Confirm -- only with no diamond anywhere in it
                    pw = self._panel_words(img)
                    conf = next((o for o in pw if _norm(o.text).startswith(("confirm", "conf", "cjiif"))), None)
                    if conf is not None and not any("diamond" in _norm(o.text) for o in pw):
                        r._click(img, (conf.cx, conf.cy), what=f"Confirm (zakup za Zent {w.text})")
                        time.sleep(1.2)
                    r.log.append(f"Time-Limited: kupione za Zent {price_text(w.text)}")
                r._dismiss_rewards()
                got += 1
                if can:
                    self.s.add("fuel")
            if int(self.s.get("fuel") or 0) >= FUEL_PER_DAY:
                r.log.append(f"baniaki paliwa na dziś: {self.s.get('fuel')}")
                return got
            img = r.frame()
            if img is None:
                return got
            W, H = img.size
            words = self._panel_words(img)
            free = [w for w in words if _norm(w.text) == "free" and w.cy < 0.4 * H
                    and any(_norm(o.text).startswith("refresh") and abs(o.cy - w.cy) < 0.1 * H for o in words)]
            spot = (free[0].cx, free[0].cy) if free else None
            if spot is None and any(_norm(o.text).startswith("refresh") for o in words if o.cy < 0.4 * H):
                # the free refresh is the GREEN button (the paid one is orange with a diamond price)
                spot = green_button(img, (0.5, 0.2, 0.64, 0.4))
            if spot is None:
                r.log.append("Time-Limited: brak darmowego odświeżenia (płatne za diamenty — pomijam)")
                return got
            r._click(img, spot, what="odświeżenie sklepu (Free)")
            time.sleep(1.5)
        return got

    def _diamond_question(self, img, words) -> bool:
        """"Survivor, sure to spend Diamonds ...?" -> Cancel. True when it was there."""
        if not any(_norm(w.text).startswith("diamond") for w in words) or not has(words, "Tips", "sure", "spend"):
            return False
        c = find_word(words, "Cancel")
        if c is not None:
            self.r._click(img, (c.cx, c.cy), what="Cancel (diamenty)")
        else:
            x = popup_close(img)
            if x is not None:
                self.r._click(img, x, what="zamknięcie (diamenty)")
        self.r.log.append("gra chciała diamenty — anulowane")
        time.sleep(1.0)
        return True

    # -- alliance techs ---------------------------------------------------------------------
    def donate_techs(self) -> int:
        """Alliance -> Alliance Techs -> the tech with the thumbs-up -> the BLUE
        Donate (Zent) until it greys out. The yellow Donate (diamonds) is never
        pressed: the click must land on blue. Ends in the chat."""
        r = self.r
        n = 0
        try:
            if not r.to_base():
                return 0
            if not r._open_side("Alliance", lambda w, h: has(w, "Gifts", "Techs", "Members", "Wars")):
                return 0
            img = r.frame()
            if img is None:
                return 0
            words = self._panel_words(img)
            t = find_word(words, "Techs", top=0.5 * img.height)
            x0, x1 = r.panel
            spot = (t.cx, t.cy) if t is not None else (x0 + 0.30 * (x1 - x0), 0.638 * img.height)
            r._click(img, spot, what="Alliance Techs")
            time.sleep(1.5)
            hex_spot = None
            for tab in (None, "Develop", "Combat", "Dominator"):
                img = r.frame()
                if img is None:
                    return 0
                words = self._panel_words(img)
                if not has(words, "Develop", "Combat", "Dominator", "Donation"):
                    r.log.append("nie otworzyły się Alliance Techs")
                    r.failure = (img, words, "Alliance Techs")
                    return 0
                if tab is not None:
                    w = find_word(words, tab, bottom=0.15 * img.height)
                    if w is None:
                        continue
                    r._click(img, (w.cx, w.cy), what=f"zakładka {tab}")
                    time.sleep(1.0)
                    img = r.frame()
                th = thumb_up(img)
                if th is not None:
                    sx = img.width / 1280
                    hex_spot = (th[0] + 31 * sx, th[1] + 23 * sx)
                    break
            if hex_spot is None:
                r.log.append("nie widzę polecanej technologii (kciuk)")
                r.failure = (img, words, "Alliance Techs — kciuk")
                return 0
            r._click(img, hex_spot, what="polecana technologia")
            time.sleep(1.2)
            misses = 0
            hold = True                               # press and hold the blue Donate (operator 09.12)
            for _ in range(30):
                img = r.frame()
                if img is None:
                    break
                words = self._panel_words(img)
                left = tech_attempts_left(words)          # "Attempts Left: 4/20" over the Zent button
                if left is not None:
                    self.s.set("tech_left", left)
                if has(words, "limit") or left == 0:
                    break
                b = zent_donate(img)
                if b is None:
                    misses += 1
                    if misses >= 2:
                        break
                    time.sleep(1.0)
                    continue
                misses = 0
                if hold and left is not None and left > 1:
                    # held a little at a time (the button can go grey under the finger), then the
                    # count read again: it must go down, or back to single taps
                    if not r.v.drag(img, b, b, steps=1, hold=min(2.0, 0.2 * left + 0.3)):
                        r.log.append("datki: przerwane (ruszyłeś myszą)")
                        break
                    time.sleep(0.8)
                    img2 = r.frame()
                    after = tech_attempts_left(self._panel_words(img2)) if img2 is not None else None
                    if after is not None and after < left:
                        n += left - after
                        self.s.set("tech_left", after)
                        continue
                    hold = False
                    r.log.append("datki: trzymanie nie zmniejsza licznika — klikam pojedynczo")
                    continue
                r._click(img, b, what="Donate (Zent)")
                n += 1
                time.sleep(0.5)
            r.log.append(f"datki na technologię: {n}")
            return n
        finally:
            img = r.frame()
            if img is not None and has(self._panel_words(img), "Attempts", "Donate"):
                x = popup_close(img)
                if x is not None:
                    r._click(img, x, what="zamknięcie okna technologii")
            r._back_out(3)
            r.back_to_chat()

    # -- event task rewards (they are not given automatically) ---------------------------
    def claim_event_rewards(self, event: str, button: str) -> int:
        """Event Center -> `event` -> its `button` window (Danger Lurks "Tasks",
        Furylord "Rewards") -> every GREEN "Claim" (a grey one = not reached yet)."""
        r = self.r
        words = self.open_event(event)
        if words is None:
            return 0
        img = r.frame()
        if img is None:
            return 0
        W, H = img.size
        words = self._panel_words(img)
        seen = {_norm(w.text) for w in words}
        if {"claimed", "all", "today"} <= seen:
            # Furylord's page: "You've claimed all event rewards for today."
            r.log.append(f"{event}: wszystkie dzisiejsze nagrody już odebrane")
            return 0
        b = find_word(words, button, bottom=0.3 * H)
        if b is not None and b.cx > 0.5 * W:
            spot = (b.cx, b.cy - 1.5 * b.h)
        elif button in EVENT_ICONS:
            spot = (EVENT_ICONS[button][0] * W, EVENT_ICONS[button][1] * H)   # its small label unread
        else:
            r.log.append(f"{event}: nie widzę „{button}”")
            return 0
        r._click(img, spot, what=f"{event}: {button}")
        time.sleep(1.5)
        if event == "Furylord":
            # "Attack Count Reward" opens on Ranking; the 1 / 2 / 4 attacks rewards are under
            # "Personal" (operator 09.12)
            img = r.frame()
            if img is not None:
                pw = next((w for w in self._panel_words(img) if _norm(w.text) == "personal"), None)
                spot = (pw.cx, pw.cy) if pw is not None else (0.576 * W, 0.238 * H)
                r._click(img, spot, what="Furylord: zakładka Personal")
                time.sleep(1.2)
        got = 0
        for _ in range(8):
            img = r.frame()
            if img is None:
                break
            words = self._panel_words(img)
            if event == "Danger Lurks":
                # the game's own count: "Launch 5 rallies ... 3/5" (the only x/5 row; operator 09.12)
                launched = rallies_launched(words)
                if launched is not None and launched > int(self.s.get("rallies") or 0):
                    self.s.set("rallies", launched)
                    r.log.append(f"rajdy według gry: {launched}/5")
            greens = [w for w in words if _norm(w.text) == "claim" and green_under(img, w)
                      and not _near_danger(words, (w.cx, w.cy), 60)]
            if not greens:
                break
            r._click(img, (greens[0].cx, greens[0].cy), what=f"{event}: Claim")
            time.sleep(1.5)
            r._dismiss_rewards()
            got += 1
        img = r.frame()
        if img is not None:
            x = popup_close(img)
            if x is not None:
                r._click(img, x, what=f"zamknięcie {button}")
                time.sleep(0.8)
        r.log.append(f"{event}: odebrano nagród za zadania: {got}")
        return got

    # -- one run ---------------------------------------------------------------------
    def run(self) -> int:
        """What is left for today, at most `max_actions` marches. Ends in the chat."""
        r, s = self.r, self.s
        done = 0
        if not self.wait_back and r.scene() == "MAPA":       # (the squad column is on the map)
            # squad 1 still out and nothing else here to do: leave at once -- bounty, trucks,
            # healing, mail... (no march needed) go on meanwhile (operator 09.12)
            img = r.frame()
            only_fights = not (s.auto_due() or s.shop_left() or s.vip_left() or not s.get("tasks_claimed")
                               or s.claim_again_due())
            if img is not None and only_fights and not self.squad1_home(img):
                self.away = True
                r.log.append("oddział 1 jeszcze w drodze — w międzyczasie inne zadania")
                return 0
        try:
            # another state's map (left after plundering) shows no Event Center tabs: home first
            from peva.hands.bounty import home_view, to_home_base
            home_view(r)
            to_home_base(r)
            if not self.g.to_map():
                r.log.append("nie udało się przejść na mapę")
                return 0
            fights = bool(s.rallies_left() or (s.fury_left() and s.fury_now()))
            if fights and not self.wait_back:
                img = r.frame()
                if img is not None and not self.squad1_home(img):
                    # squad 1 still out ("zz" not there): nothing to march now, look again soon
                    self.home = False
                    self.away = True
                    r.log.append("oddział 1 jeszcze w drodze — wracam do tego za 5 min")
                    s.d["fights_wait_until"] = time.time() + FIGHTS_WAIT_S
            if s.rallies_left() and self.home:
                st = self.danger_status()
                self.close_events()
                if st:
                    s.set("rally_done", True)
                    r.log.append("Danger Lurks: zadania na dziś zrobione")
            # Furylord first while it is on the map (3 h of every 6): both need squad 1, and a
            # rally keeps it away long -- rallies can be done any time (09.12: 4 rallies, Furylord 0/4)
            if s.fury_left() and s.fury_now() and done < self.max_actions and self.home:
                while s.fury_left() and done < self.max_actions and self.home:
                    if not self.furylord():
                        break
                    done += 1
                self.close_events()
            while s.rallies_left() and done < self.max_actions and self.home:
                if not self.boomer_rally():
                    break
                done += 1
                if not self.home:
                    break                       # squad 1 not back yet: the next rally on a later run
            if s.auto_due():
                self.auto_team_up()
                self.close_events()
            if done:
                # the reward of a hit shows up only after the fight is over: one more look later
                # (09.12 04:24: the 4th Furylord's reward was not there yet and stayed unclaimed)
                s.set("claim_again_at", time.time() + CLAIM_AGAIN_S)
            again = s.claim_again_due()
            if done or again or not s.get("tasks_claimed"):
                if again and not done:
                    s.set("claim_again_at", 0)
                # rally / attack task rewards wait for a "Claim" (green when reached)
                self.claim_event_rewards("Danger Lurks", "Tasks")
                if s.fury_day():                   # (no Furylord tab on Sundays)
                    self.claim_event_rewards("Furylord", "Rewards")
                s.set("tasks_claimed", True)
                self.close_events()
            self.battle_rewards()
            if self.shop_and_vip and s.shop_left():
                s.add("shop_tries")
                got = self.shop_freebies()
                if got is not None:
                    s.set("shop_done", True)
            if self.shop_and_vip and s.vip_left() and r.scene() in ("BAZA", "MAPA"):
                got = self.vip_freebies()          # (a try is counted only when the red dot was there)
                if got:                            # done only when something was really taken
                    s.set("vip_ok", True)
            return done
        finally:
            img = r.frame()
            if img is not None:
                self._confirm_popups(img)
            self.close_events()
            r.back_to_chat()

