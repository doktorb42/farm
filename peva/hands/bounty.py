"""Bounty Missions (from the operator's recordings record_20261126_145822 /
_162044): map -> bounty icon (left column) -> "Bounty Missions".

  Personal Missions: 6 cards (S orange, A purple, B blue) with GO ->
      Quick Deploy -> Dispatch (heroes are not the marching squads).
  Tuesday and Saturday (game time) first refresh the list until every free
      card is S ("Lock Orange Missions" stays ticked, so S cards stay):
      refresh tickets first, then diamonds - at most 10 diamond refreshes a
      day (the operator's limit: 1000 diamonds). Other days: send as they are.
  Ally Missions: "Help" up to the game's 5 a day.

Plundering other states' bounties (searching another state's map) is not
done here yet; the truck rules (never 772, SvS only the enemy) will apply.
"""
from __future__ import annotations

import re
import time

from PIL import Image

from peva.hands.verify import Word, _norm

BOUNTY_ICON = (0.016, 0.678)
CARD_X = (0.414, 0.5, 0.586)
GO_Y = (0.578, 0.840)
TIER_DX, TIER_DY = -0.031, -0.167      # card background sample from its GO button
PERSONAL_TAB = (0.415, 0.317)
ALLY_TAB = (0.573, 0.317)
REFRESH = (0.5, 0.948)
QUICK_DEPLOY = (0.442, 0.957)
DISPATCH = (0.559, 0.954)
S_DAYS = (1, 5)                        # Tuesday, Saturday (Monday = 0), game time
DIAMOND_REFRESHES = 10                 # the operator's daily limit (100 diamonds each = 1000)
REFRESH_MAX = 40


def card_tier(img, cx: float, gy: float) -> str:
    """Card background above its GO: "S" orange, "A" purple, "B" blue-grey."""
    import numpy as np
    W, H = img.size
    x, y = (cx + TIER_DX) * W, (gy + TIER_DY) * H
    a = np.asarray(img.convert("RGB").crop((int(x - 5), int(y - 20), int(x + 5), int(y + 20)))).astype(int)
    if a.size == 0:
        return "?"
    r, g, b = a.reshape(-1, 3).mean(0)
    if r - b > 100:
        return "S"
    if r > g + 25 and b > g + 25:
        return "A"
    return "B"


def blue_button(img, x: float, y: float) -> bool:
    """A blue GO button around (x, y) (its white "GO" is not always read)."""
    import numpy as np
    W, H = img.size
    box = (int(x - 0.03 * W), int(y - 0.012 * H), int(x + 0.03 * W), int(y + 0.012 * H))
    a = np.asarray(img.convert("RGB").crop(box)).astype(int)
    if a.size == 0:
        return False
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    return bool(((b > 170) & (r < 120) & (g > 90) & (g < 190)).mean() > 0.5)


def counter(words, key: str, total: int) -> int | None:
    """"Queue: 0/6", "Ally:O/5" -> the done count."""
    text = " ".join(w.text for w in words)
    m = re.search(key + r"\W*([0-9Oo])\s*/\s*" + str(total), text, re.I)
    return int(m.group(1).replace("O", "0").replace("o", "0")) if m else None


def refresh_cost(words, H: int) -> str:
    """The Refresh button: "ticket" ("7/1"), "diamond" (a plain price) or "?"."""
    near = [w for w in words if w.cy > 0.9 * H]
    text = " ".join(w.text for w in near)
    if re.search(r"\d+\s*[/|\\]\s*[1lI]\b", text):      # "8/1" (OCR: "8/l", "8|1")
        return "ticket"
    if re.search(r"\b\d{2,4}\b", text):
        return "diamond"
    return "?"


def has_bounty_counters(words) -> bool:
    """"Bounty Queue: 4/6" / "Assist Ally: 5/5" in the window's header."""
    text = " ".join(w.text for w in words)
    return bool(re.search(r"(Queue|Ally|Others)\W*[0-9Oo]\s*/\s*[56]", text, re.I))


class Bounty:
    def __init__(self, routines, events) -> None:
        self.r = routines
        self.ev = events

    def _words(self, img):
        return self.ev._panel_words(img)

    def _at(self, img, f, what):
        return self.r._click(img, (f[0] * img.width, f[1] * img.height), what=what)

    def open(self) -> list | None:
        from peva.hands.routines import Gatherer
        r = self.r
        img = r.frame()
        words = self._words(img) if img is not None else []
        # the window is open already (title, tabs or counters -- OCR glues "BountyMissions")
        if any(_norm(w.text).startswith(("bounty", "personalmission", "allymission", "plunderothers"))
               for w in words) or has_bounty_counters(words):
            return words
        if not Gatherer(r).to_map():
            r.log.append("bounty: nie doszłam na mapę")
            return None
        img = r.frame()
        from peva.hands.routines import left_icon
        spot = left_icon(img, "bounty")
        if spot is not None:
            r._click(img, spot, what="Bounty Missions")
        elif not via_task_center(r):
            # no button on the map (nothing dispatched): the base's Task Center -> Dispatch
            return None
        words = []
        for _ in range(5):
            time.sleep(1.2)
            img = r.frame()
            words = self._words(img) if img is not None else []
            if any(_norm(w.text) == "bounty" for w in words):
                break
        if not any(_norm(w.text) == "bounty" for w in words):
            r.log.append("bounty: okno się nie otworzyło")
            r.failure = (img, words, "Bounty Missions")
            return None
        return words

    # -- ally missions ---------------------------------------------------------------
    def assist(self) -> int:
        r = self.r
        words = self.open()
        if words is None:
            return 0
        if (counter(words, "Ally", 5) or 0) >= 5:
            return 0
        img = r.frame()
        self._at(img, ALLY_TAB, "Ally Missions")
        time.sleep(1.2)
        got = 0
        for _ in range(5):
            img = r.frame()
            words = self._words(img) if img is not None else []
            if (counter(words, "Ally", 5) or 0) >= 5:
                break
            helps = [w for w in words if _norm(w.text) == "help"]
            if not helps:
                break
            r._click(img, (helps[0].cx, helps[0].cy), what="Help (bounty sojusznika)")
            time.sleep(1.5)
            self._close_rewards()
            got += 1
        r.log.append(f"bounty: pomoc sojusznikom {got}")
        return got

    # -- personal missions -----------------------------------------------------------
    def cards(self, img, words):
        """Free cards (with a GO button): [(tier, (x, y) of GO)]."""
        W, H = img.size
        out = []
        for gy in GO_Y:
            for cx in CARD_X:
                go = next((w for w in words if _norm(w.text) == "go" and abs(w.cx - cx * W) < 0.04 * W
                           and abs(w.cy - gy * H) < 0.04 * H), None)
                spot = (go.cx, go.cy) if go is not None else (blue_button(img, cx * W, gy * H) and (cx * W, gy * H))
                if not spot:
                    continue
                # the "Plunder Mission" card (Plunder Others x/5) is a counter, not a mission to send
                if any(_norm(w.text).startswith(("plunder", "others")) and abs(w.cx - cx * W) < 0.05 * W
                       and gy * H - 0.2 * H < w.cy < gy * H for w in words):
                    continue
                out.append((card_tier(img, cx, gy), spot))
        return out

    def refresh_to_s(self, state) -> int:
        """S days: refresh until every free card is S. Tickets first, then at most
        DIAMOND_REFRESHES paid ones a day (counted in the day state)."""
        r = self.r
        n = 0
        for _ in range(REFRESH_MAX):
            img = r.frame()
            if img is None:
                break
            words = self._words(img)
            free = self.cards(img, words)
            if not free or all(t == "S" for t, _ in free):
                break
            cost = refresh_cost(words, img.height)
            if cost == "?":
                # the price on the button is small: read just the button, enlarged
                W, H = img.size
                for sc in (2, 1):
                    btn = self.ev._box(img, (0.38 * W, 0.9 * H, 0.62 * W, H), sc)
                    cost = refresh_cost(btn, H)
                    if cost != "?":
                        break
            if cost == "diamond":
                if int(state.get("bounty_diamond_refreshes") or 0) >= DIAMOND_REFRESHES:
                    r.log.append("bounty: limit 10 odświeżeń za diamenty na dziś")
                    break
            elif cost != "ticket":
                r.log.append("bounty: nie rozpoznaję ceny odświeżenia — nie odświeżam")
                break
            self._at(img, REFRESH, "odśwież bounty (" + ("bilet" if cost == "ticket" else "100 diamentów") + ")")
            time.sleep(1.5)
            img = r.frame()
            words = self._words(img) if img is not None else []
            conf = next((w for w in words if _norm(w.text).startswith(("confirm", "conf", "cjiif"))), None)
            if conf is not None:
                if cost != "diamond":
                    r.log.append("bounty: niespodziewane pytanie przy odświeżeniu — anuluję")
                    c = next((w for w in words if _norm(w.text) == "cancel"), None)
                    if c is not None:
                        r._click(img, (c.cx, c.cy), what="Cancel")
                    break
                r._click(img, (conf.cx, conf.cy), what="Confirm (odświeżenie za diamenty)")
                time.sleep(1.2)
            if cost == "diamond":
                state.add("bounty_diamond_refreshes")
            n += 1
        return n

    def _close_rewards(self) -> None:
        """The reward screen after Claim / Help ("Congratulations" or the rewards with
        "Mission Records" under them): a tap beside it closes it."""
        r = self.r
        for _ in range(2):
            img = r.frame()
            if img is None:
                return
            words = self._words(img)
            keys = {_norm(w.text) for w in words}
            if not (any(k.startswith("congratulation") for k in keys) or {"mission", "records"} <= keys
                    or ("records" in keys and "bounty" not in keys)):
                return
            self._at(img, (0.5, 0.9), "zamknięcie nagród (obok)")
            time.sleep(1.0)

    def claim_done(self) -> int:
        """Finished personal missions: their green "Claim"."""
        from peva.hands.events import green_under
        r = self.r
        got = 0
        for _ in range(6):
            img = r.frame()
            if img is None:
                break
            W, H = img.size
            spots = [(cx * W, gy * H) for gy in GO_Y for cx in CARD_X
                     if green_under(img, Word("Claim", cx * W - 18, gy * H - 7, 36, 14))]
            if not spots:
                break
            r._click(img, spots[0], what="Claim (ukończone bounty)")
            time.sleep(1.5)
            self._close_rewards()
            got += 1
        if got:
            r.log.append(f"bounty: odebrane nagrody {got}")
        return got

    all_done = False                      # "PERFECT" on every card: today's missions are finished

    def dispatch_all(self, only_s: bool = False) -> int:
        """Send the free missions, S first. only_s (gold days: Tuesday, Saturday): nothing
        but S -- the A/B/C cards wait to be refreshed into S (operator 09.12)."""
        r = self.r
        sent = 0
        for _ in range(6):
            words = self.open()
            if words is None:
                break
            q = counter(words, "Queue", 6)
            if (q or 0) >= 6:
                r.log.append("bounty: kolejka pełna (6/6)")
                break
            img = r.frame()
            self._at(img, PERSONAL_TAB, "Personal Missions")   # never the Ally tab (its blue Help)
            time.sleep(1.0)
            img = r.frame()
            free = self.cards(img, self._words(img))
            if not free:
                words2 = self._words(img)
                if sum(_norm(w.text).startswith("perfect") for w in words2) >= 2:
                    # "PERFECT" stamps: today's missions are all done -- nothing to send, not an error
                    r.log.append("bounty: wszystkie dzisiejsze misje zrobione (PERFECT)")
                    if not q:                            # nothing in progress either
                        self.all_done = True
                    break
                timers = sum(bool(re.fullmatch(r"\d{1,2}:\d{2}:\d{2}", w.text.strip())) for w in words2)
                if timers or q:
                    r.log.append(f"bounty: wszystkie misje w drodze albo zrobione (kolejka {q if q is not None else '?'}/6)")
                    break
                r.log.append(f"bounty: nie widzę misji z GO (kolejka {q if q is not None else '?'}/6)")
                r.failure = (img, [], "bounty — misje")
                break
            free.sort(key=lambda c: c[0] != "S")              # S first
            if only_s:
                free = [c for c in free if c[0] == "S"]
                if not free:
                    r.log.append("bounty: dzień złotych — nie ma już misji S, A/B zostawiam do odświeżenia")
                    break
            tier, go = free[0]
            r._click(img, go, what=f"GO (bounty {tier})")
            time.sleep(1.5)
            img = r.frame()
            if img is None:
                break
            self._at(img, QUICK_DEPLOY, "Quick Deploy")
            time.sleep(1.0)
            img = r.frame()
            self._at(img, DISPATCH, "Dispatch")
            time.sleep(1.8)
            img = r.frame()
            words = self._words(img) if img is not None else []
            if any(_norm(w.text).startswith("dispatch") for w in words):
                r.log.append(f"bounty {tier}: nie dało się wysłać (warunki?) — zostawiam")
                from peva.hands.recover import popup_close
                x = popup_close(img)
                if x is None:
                    # the mission panel has no X: a tap on the grass beside it (15.12)
                    from peva.hands.routines import GRASS
                    x = (GRASS[0] * img.width, GRASS[1] * img.height)
                r._click(img, x, what="zamknięcie misji")
                time.sleep(1.0)
                break
            sent += 1
            r.log.append(f"bounty {tier} wysłane")
        return sent


def run(routines, events) -> str:
    from peva.hands.events import game_now
    b = Bounty(routines, events)
    st = events.s
    try:
        helped = b.assist()
        refreshed = 0
        words = b.open()
        if words is not None:
            img = routines.frame()
            b._at(img, PERSONAL_TAB, "Personal Missions")
            time.sleep(1.2)
            if game_now(st.d.get("offset_h", -2)).weekday() in S_DAYS:
                refreshed = b.refresh_to_s(st)
        claimed = b.claim_done() if words is not None else 0
        img = routines.frame()
        if img is not None:
            ws = b._words(img)
            done = counter(ws, "Others", 5)          # "Plunder Others: 3/5" (the game's own count)
            if done is not None:
                st.set("bounty_plunders", done)
            # the panel's other counters, for the day plan: "Bounty Queue: 6/6", "Assist Ally: 5/5"
            q, a = counter(ws, "Queue", 6), counter(ws, "Ally", 5)
            if q is not None:
                st.set("bounty_queue", q)
            if a is not None:
                st.set("bounty_assist", a)
        sent = b.dispatch_all(only_s=game_now(st.d.get("offset_h", -2)).weekday() in S_DAYS)
        if b.all_done:
            st.set("bounty_done", True)       # operator 09.12: all missions finished -> not again today
        return f"bounty: pomoc {helped}, odebrane {claimed}, odświeżenia {refreshed}, wysłane {sent}"
    finally:
        _leave(routines)
        home_view(routines)
        to_home_base(routines)            # never stay on another state's map
        routines.back_to_chat()


def to_home_base(r) -> bool:
    """Map (also another state's, after plundering) -> own base: the bottom-right
    Headquarters button, as the operator (record_20261126_184735)."""
    from peva.hands.routines import WORLD_BUTTON
    if r.scene() == "BAZA":
        return True
    if not r.to_base():
        return False
    for _ in range(2):
        if r.scene() == "BAZA":
            return True
        img = r.frame()
        if img is None:
            return False
        r._click(img, (WORLD_BUTTON[0] * img.width, WORLD_BUTTON[1] * img.height), what="Headquarters")
        end = time.monotonic() + 25
        while time.monotonic() < end:
            time.sleep(0.8)
            if r.scene() == "BAZA":
                time.sleep(1.0)
                return True
    r.log.append("nie wróciłam do bazy")
    return False


def task_center_spot(img):
    """The Task Center building in the base, by its picture. (x, y) or None."""
    import cv2
    import numpy as np
    from pathlib import Path
    try:
        tpl = np.asarray(Image.open(Path(__file__).with_name("templates") / "task_center.png").convert("L"))
    except OSError:
        return None
    W, H = img.size
    sx = W / 1280
    if abs(sx - 1) > 0.02:
        tpl = cv2.resize(tpl, (round(tpl.shape[1] * sx), round(tpl.shape[0] * sx)))
    g = np.asarray(img.convert("L"))
    res = cv2.matchTemplate(g, tpl, cv2.TM_CCOEFF_NORMED)
    _, best, _, at = cv2.minMaxLoc(res)
    if best < 0.6:
        return None
    return at[0] + tpl.shape[1] / 2, at[1] + tpl.shape[0] / 2


def task_dispatch_spot(img, building):
    """The Task Center's own "Dispatch" icon (a paper with a gear; the Bookstore's
    Dispatch is a house) just right-below the clicked building. (x, y) or None."""
    import cv2
    import numpy as np
    from pathlib import Path
    try:
        tpl = np.asarray(Image.open(Path(__file__).with_name("templates") / "task_dispatch.png").convert("L"))
    except OSError:
        return None
    W, H = img.size
    sx = W / 1280
    if abs(sx - 1) > 0.02:
        tpl = cv2.resize(tpl, (round(tpl.shape[1] * sx), round(tpl.shape[0] * sx)))
    x0, y0 = max(0, int(building[0] - 0.1 * W)), max(0, int(building[1]))
    x1, y1 = min(W, int(building[0] + 0.12 * W)), min(H, int(building[1] + 0.22 * H))
    g = np.asarray(img.convert("L").crop((x0, y0, x1, y1)))
    if g.shape[0] < tpl.shape[0] or g.shape[1] < tpl.shape[1]:
        return None
    res = cv2.matchTemplate(g, tpl, cv2.TM_CCOEFF_NORMED)
    _, best, _, at = cv2.minMaxLoc(res)
    if best < 0.75:
        return None
    return x0 + at[0] + tpl.shape[1] / 2, y0 + at[1] + tpl.shape[0] / 2


def home_view(r) -> None:
    """After looking around a zoomed-out map (the magnifier is gone there): the
    bottom-right Headquarters button brings the normal view back (the operator)."""
    from peva.hands.routines import WORLD_BUTTON
    if r.scene() in ("MAPA", "BAZA", "CZAT"):
        return
    for _ in range(2):
        img = r.frame()
        if img is None:
            return
        r._click(img, (WORLD_BUTTON[0] * img.width, WORLD_BUTTON[1] * img.height), what="Headquarters (widok)")
        end = time.monotonic() + 8
        while time.monotonic() < end:
            time.sleep(0.8)
            if r.scene() in ("MAPA", "BAZA"):
                return


def via_task_center(r) -> bool:
    """Base -> Task Center -> "Dispatch" (opens Bounty Missions)."""
    if not to_home_base(r):
        r.log.append("bounty: nie doszłam do bazy (Task Center)")
        return False
    img = r.frame()
    spot = task_center_spot(img) if img is not None else None
    if spot is None:
        r.log.append("bounty: nie widzę budynku Task Center w bazie")
        r.failure = (img, [], "Task Center")
        return False
    r._click(img, spot, what="Task Center")
    time.sleep(1.2)
    img = r.frame()
    d = task_dispatch_spot(img, spot) if img is not None else None
    if d is None:
        r.log.append("bounty: po kliknięciu nie widzę przycisku Dispatch Task Center — nic nie wybieram")
        r.failure = (img, [], "Task Center — menu")
        if img is not None:                                # a tap on empty ground closes the building menu
            r._click(img, (0.58 * img.width, 0.4 * img.height), what="zamknięcie menu budynku")
        return False
    r._click(img, d, what="Dispatch (Bounty)")
    return True


def _leave(r) -> None:
    """Out of the Bounty window (round back arrow bottom-left) and of popups."""
    from peva.hands.verify import back_button
    for _ in range(3):
        if r.scene() in ("MAPA", "BAZA", "CZAT"):
            return
        img = r.frame()
        if img is None:
            return
        spot = back_button(img, (int(0.37 * img.width), int(0.63 * img.width)))
        if spot is None:
            r._back_out(1)
        else:
            r._click(img, spot, what="wyjście z Bounty")
        time.sleep(1.0)


# -- plundering other states' S bounties (record_20261126_171957 / _172114) -----------------
# Bookmarks (magnifier -> "Special" star tab: "State 773 X:498 Y:45" + GO) -> zoom the map
# out -> ORANGE bounty icons (S; purple A, blue B) -> click (a "Select" menu when several
# overlap: the row with the orange icon) -> popup (title, star, share) -> Share -> copy
# "#773 X:549 Y:436" (clipboard) -> state rules (never 772, SvS only the enemy) -> the
# swords "Plunder" under the bubble -> "Congratulations". 5 a day ("Plunder Others x/5").
# Until the operator switches it on ("bounty_plunder_live"), everything runs except the
# Plunder click: the target is only written to the log.

PLUNDER_PER_DAY = 5
ZOOM_OUT = -11                    # the operator: -10, -2, +1 (from the closest zoom)
SPECIAL_TAB = (0.437, 0.06)
# the coordinate bar at the top of the search panel (record_20261209_143719): "#", "X", "Y", search
COORD_STATE = (0.439, 0.139)
COORD_X = (0.498, 0.136)
COORD_Y = (0.554, 0.139)
COORD_GO = (0.592, 0.136)


def orange_icons(img) -> list[tuple[float, float]]:
    """Zoomed-out map: orange (S) bounty icons that carry a level label under them
    (orange trucks have none). Nearest to the centre first."""
    import cv2
    import numpy as np
    W, H = img.size
    sx = W / 1280
    a = np.asarray(img.convert("RGB"))
    hsv = cv2.cvtColor(a, cv2.COLOR_RGB2HSV)
    m = ((hsv[..., 0] >= 8) & (hsv[..., 0] <= 20) & (hsv[..., 1] > 150) & (hsv[..., 2] > 200)).astype(np.uint8)
    m[: int(0.12 * H)] = 0
    m[int(0.9 * H):] = 0
    m[:, : int(0.09 * W)] = 0
    m[:, int(0.94 * W):] = 0
    n, _, st, cents = cv2.connectedComponentsWithStats(m, 8)
    out = []
    for i in range(1, n):
        x, y, w, h, area = st[i]
        if not (6 * sx <= w <= 26 * sx and 5 * sx <= h <= 18 * sx and 30 * sx * sx <= area <= 350 * sx * sx):
            continue
        cx, cy = cents[i]
        lab = a[int(y + h + 2 * sx):int(y + h + 14 * sx), int(cx - 6 * sx):int(cx + 6 * sx)].astype(int)
        if lab.size == 0 or (lab.max(axis=2) < 90).mean() < 0.25 or (lab.min(axis=2) > 190).mean() < 0.04:
            continue        # no dark level label with a white digit under it: a truck or a shadow, not a bounty
        inside = a[y:y + h, x:x + w].astype(int)
        if (inside.min(axis=2) > 190).mean() > 0.08:
            continue        # a white digit INSIDE the orange: a city's level badge, not a bounty icon
        row = a[int(y + h + 7 * sx), :].astype(int) if y + h + 7 * sx < H else None
        if row is not None:
            side = [int(cx + d * sx) for d in (-17, -20, 17, 20)]
            if sum(1 for xx in side if 0 <= xx < W and row[xx].max() < 110) >= 3:
                continue    # the dark bar under it is wide: a city / base name plate, not the small level oval
        out.append((float(cx), float(cy)))
    return sorted(out, key=lambda p: (p[0] - W / 2) ** 2 + (p[1] - H / 2) ** 2)


CITY_WORDS = ("owner", "capture", "recommended", "garrison", "initially", "occupied", "teleport", "scout")


def not_bounty(words) -> bool:
    """A popup of a city / player base / building rather than a bounty mission."""
    return sum(1 for w in words if _norm(w.text).startswith(CITY_WORDS)) >= 1


def popup_box(img):
    """The white bounty popup (title / rewards): (x0, y0, x1, y1) or None."""
    import cv2
    import numpy as np
    W, H = img.size
    sx = W / 1280
    a = np.asarray(img.convert("RGB"))
    w = ((a.min(axis=2) > 215) & (a.max(axis=2) < 250)).astype(np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(w, 8)
    best = None
    for i in range(1, n):
        x, y, bw, bh, area = st[i]
        if 180 * sx <= bw <= 300 * sx and 70 * sx <= bh <= 140 * sx and area > 0.3 * bw * bh:
            if best is None or area > best[4]:
                best = (x, y, bw, bh, area)
    return None if best is None else (best[0], best[1], best[0] + best[2], best[1] + best[3])


def share_icon(img, box):
    """The right one of the two blue badges (star, share) at the popup's top edge."""
    import cv2
    import numpy as np
    x0, y0, x1, _ = box
    sx = img.width / 1280
    a = np.asarray(img.convert("RGB").crop((int(x0 + 0.5 * (x1 - x0)), int(y0 - 6 * sx), int(x1 + 4 * sx),
                                            int(y0 + 32 * sx))))
    hsv = cv2.cvtColor(a, cv2.COLOR_RGB2HSV)
    m = ((hsv[..., 0] >= 95) & (hsv[..., 0] <= 112) & (hsv[..., 1] > 110) & (hsv[..., 2] > 150)).astype(np.uint8)
    n, _, st, cents = cv2.connectedComponentsWithStats(m, 8)
    blobs = [cents[i] for i in range(1, n) if st[i, 4] > 120 * sx * sx]
    if not blobs:
        return None
    cx, cy = max(blobs, key=lambda c: c[0])
    return x0 + 0.5 * (x1 - x0) + cx, y0 - 6 * sx + cy


def copy_icon(img, coord):
    """Share window: the dark round copy icon right of "[#:769 X:468 Y:556]"."""
    import numpy as np
    sx = img.width / 1280
    x0, y0 = int(coord.x + coord.w), int(coord.cy - 13 * sx)
    a = np.asarray(img.convert("RGB").crop((x0, y0, int(x0 + 60 * sx), int(coord.cy + 13 * sx)))).astype(int)
    if a.size == 0:
        return None
    import cv2
    m = (a.max(axis=2) < 110).astype(np.uint8)
    n, _, st, cents = cv2.connectedComponentsWithStats(m, 8)
    blobs = [(cents[i][0], cents[i][1]) for i in range(1, n)
             if 12 * sx <= st[i, 2] <= 26 * sx and 12 * sx <= st[i, 3] <= 26 * sx and st[i, 4] > 40 * sx * sx]
    if not blobs:
        return None
    bx, by = min(blobs)                         # the first round icon right of the text
    return x0 + float(bx), y0 + float(by)


def copied_state(text: str | None) -> int | None:
    from peva.hands.trucks import state_of
    return state_of(text or "")


def map_state(words) -> int | None:
    """Top-left of the map: "State #769" (the state being looked at) or "State 769"."""
    txt = " ".join(w.text for w in words)
    txt = re.sub(r"(?<=\d)[Oo]|[Oo](?=\d)", "0", txt)
    m = re.search(r"[Ss]tate\s*#?\s*([0-9]{3,4})", txt) or re.search(r"#\s*([0-9]{3,4})", txt)
    return int(m.group(1)) if m else None


def same_place(a: str, b: str) -> bool:
    """"769:556:39" vs "769:557:39": one OCR digit off is the same bookmark."""
    pa, pb = a.split(":"), b.split(":")
    if len(pa) != 3 or len(pb) != 3 or pa[0] != pb[0]:
        return a == b
    for u, v in zip(pa[1:], pb[1:]):
        if u == "?" or v == "?":
            continue
        if abs(int(u) - int(v)) > 1:
            return False
    return True


class BountyPlunder:
    def __init__(self, routines, events, root) -> None:
        from peva.hands.trucks import load_rules
        self.r = routines
        self.ev = events
        self.rules = load_rules(root)
        self.live = bool(self.rules.get("bounty_plunder_live"))

    def _words(self, img):
        return self.ev._panel_words(img)

    def _rows(self, img):
        """Visible Special rows: [(key, state, title, (GO x, y))]. key = "state:x:y"
        (the place's coordinates: the same place under any name)."""
        W, H = img.size
        words = self.ev._box(img, (0.36 * W, 0.11 * H, 0.64 * W, 0.36 * H), 2)
        if not any(_norm(w.text).startswith("state") for w in words):
            # the enlarged read missed: the plain full-screen read, list part
            words = [w for w in self.r.v.ocr_words(img) if 0.36 * W <= w.cx <= 0.64 * W and 0.11 * H <= w.cy <= 0.36 * H]
        out = []
        for w in words:
            if not _norm(w.text).startswith("state"):
                continue
            row = sorted((o for o in words if abs(o.cy - w.cy) < 1.2 * w.h and o.x >= w.x), key=lambda o: o.x)
            txt = " ".join(o.text for o in row)        # "State 769 X:557 Y:39" (or glued: "State769 X:557")
            fix = re.sub(r"(?<=\d)[Oo]|[Oo](?=\d)", "0", txt)
            m = re.search(r"[Ss]tate\W*([0-9]{3,4})", fix)
            if not m:
                continue
            num = m.group(1)
            go = next((o for o in words if _norm(o.text) == "go" and abs(o.cy - w.cy) < 0.06 * H), None)
            spot = (go.cx, go.cy) if go is not None else (0.585 * W, w.cy - 0.021 * H)   # GO: fixed column
            fix = fix.replace("S", "5").replace("B", "8")
            xs = re.search(r"[Xx]\W*(\d{1,4})", fix)
            ys = re.search(r"[Yy]\W*(\d{1,4})", fix)
            key = f"{num}:{xs.group(1) if xs else '?'}:{ys.group(1) if ys else '?'}"
            # the name (the operator's: 1, 2, ... END) sits just above "State"
            title = " ".join(o.text for o in words if 0.01 * H < w.cy - o.cy < 0.06 * H
                             and abs(o.x - w.x) < 0.03 * W)
            out.append((key, int(num), title, spot))
        return sorted(out, key=lambda o: o[3][1])          # top to bottom, as the list goes

    def next_bookmark(self, seen: set):
        row = self._next_bookmark(seen)
        if row is None:
            # leave the Special list and the search panel open = stuck for later tasks:
            # a tap on the grass closes them (the operator), twice: the list, then the panel
            from peva.hands.routines import GRASS
            for _ in range(2):
                img = self.r.frame()
                if img is None:
                    break
                self.r._click(img, (GRASS[0] * img.width, GRASS[1] * img.height), what="trawa (zamknięcie wyszukiwania)")
                time.sleep(0.8)
        return row

    def _next_bookmark(self, seen: set):
        """Open Special and scroll (drag the list up, as the operator) to the first
        place not visited in this run. (key, state, title, GO spot) or None when
        the list is done (past "END", or the list stops moving)."""
        from peva.hands.routines import Gatherer
        r = self.r
        g = Gatherer(r)
        if not g.to_map() or not g.open_search():
            return None
        img = r.frame()
        r._click(img, (SPECIAL_TAB[0] * img.width, SPECIAL_TAB[1] * img.height), what="ulubione (Special)")
        time.sleep(1.2)
        last = None
        stuck = False
        empty = 0
        skipped: set = set()
        for _ in range(30):
            img = r.frame()
            if img is None:
                return None
            rows = self._rows(img)
            W, H = img.size
            if not rows:
                # an empty Special list (a farm without bookmarks, 10.12: "Survivor, no marked
                # spots yet."): nothing to do -- no failure picture
                if any("marked" in _norm(w.text) for w in r.v.ocr_words(img)):
                    r.log.append("ulubione: brak zapisanych miejsc")
                    return None
                # nothing read: a moment later again, then a nudge, then give up (with a picture)
                empty += 1
                if empty >= 3:
                    r.log.append("ulubione: nie odczytałam listy — koniec")
                    r.failure = (img, [], "ulubione — lista")
                    return None
                if empty == 2:
                    r.v.drag(img, (0.46 * W, 0.30 * H), (0.46 * W, 0.24 * H), steps=20, hold=0.5)
                time.sleep(1.0)
                continue
            empty = 0
            seen_txt = ", ".join(f"{t or '?'}({k})" for k, _, t, _ in rows)
            for row in rows:
                if not any(same_place(row[0], k) for k in seen) and not self._state_ok(row[1]):
                    seen.add(row[0])                       # (SvS: only the enemy state) -- skip on the list
                    if row[1] not in skipped:
                        skipped.add(row[1])
                        r.log.append(f"ulubione: #{row[1] or '?'} — zasady nie pozwalają, pomijam na liście")
            for row in rows:
                if not any(same_place(row[0], k) for k in seen):
                    r.log.append(f"ulubione: widzę {seen_txt} → wybieram {row[2] or row[0]}")
                    return row
            if any(_norm(t) == "end" for _, _, t, _ in rows):
                r.log.append("ulubione: koniec listy (END)")
                return None                                # the last place (named END) already done
            keys = [k for k, _, _, _ in rows]
            big = keys == last
            if big and stuck:
                r.log.append(f"ulubione: lista się nie przesuwa ({seen_txt}) — koniec")
                return None                                # even a longer pull did not move it: its end
            stuck = big
            last = keys
            # a bit less than one row, slowly and held (every row shows whole at some point, no
            # fling); when that did not move the list, one longer pull before calling it the end
            r.v.drag(img, (0.46 * W, 0.30 * H), (0.46 * W, 0.17 * H if big else 0.22 * H), steps=20, hold=0.5)
            time.sleep(0.8)
        return None

    def bookmarks(self) -> list[tuple[int, tuple[float, float]]]:
        """The visible rows only (kept for the tests / old callers)."""
        img = self.r.frame()
        return [(st, go) for _, st, _, go in (self._rows(img) if img is not None else [])]

    def _state_ok(self, state) -> bool:
        from peva.hands.trucks import allowed_state
        return allowed_state(state, self.rules.get("svs_enemy_state"))

    def goto(self, state: int, x: int, y: int) -> bool:
        """Magnifier -> the coordinate bar: "#" state, X, Y typed in, the search button (as the
        operator recorded). The typed numbers are read back before going: a wrong state = no."""
        from peva.hands.routines import GRASS, Gatherer
        r = self.r
        g = Gatherer(r)
        if not g.to_map() or not g.open_search():
            r.log.append("współrzędne: nie otworzyłam wyszukiwania")
            return False
        img = r.frame()
        if img is None:
            return False
        W, H = img.size
        for spot, val in ((COORD_STATE, state), (COORD_X, x), (COORD_Y, y)):
            if not r.v.type_into(img, (spot[0] * W, spot[1] * H), str(val)):
                r.log.append("współrzędne: " + ("; ".join(r.v.log) or "nie wpisałam"))
                return False
            time.sleep(0.35)
        time.sleep(0.5)
        img = r.frame()
        if img is None:
            return False
        bar = self.ev._box(img, (0.39 * W, 0.11 * H, 0.61 * W, 0.17 * H), 3)
        nums = [int(n) for n in re.findall(r"\d{1,4}", " ".join(w.text for w in bar))]
        if state not in nums:
            # the state field is what keeps us off 772: unread or wrong = not going there
            r.log.append(f"współrzędne: w polu stanu nie widzę #{state} (odczyt {nums}) — nie jadę")
            r.failure = (img, bar, "współrzędne — pole stanu")
            for _ in range(2):
                r._click(img, (GRASS[0] * W, GRASS[1] * H), what="trawa (zamknięcie wyszukiwania)")
                time.sleep(0.6)
            return False
        r._click(img, (COORD_GO[0] * W, COORD_GO[1] * H), what=f"szukaj #{state} X{x} Y{y}")
        time.sleep(3.0)
        return True

    def run_places(self, places, left: int) -> int:
        """The operator's own list (panel): the ones the rules allow, in list order."""
        r = self.r
        done = 0
        ok = [p for p in places if p.get("on", True) and self._state_ok(p["state"])]
        skipped = sorted({p["state"] for p in places if p.get("on", True) and not self._state_ok(p["state"])})
        if skipped:
            r.log.append("miejsca: pomijam stany spoza zasad: " + ", ".join(f"#{s}" for s in skipped))
        for p in ok:
            if done >= left:
                break
            where = f"#{p['state']} · {p['x']} · {p['y']}" + (f" ({p['name']})" if p.get("name") else "")
            if not self.goto(p["state"], p["x"], p["y"]):
                r.log.append(f"miejsce {where}: nie doszłam")
                continue
            got = self._area(p["state"], left - done)
            done += got
            r.log.append(f"miejsce {where}: splądrowane {got}")
        return done

    def run(self, left: int, places=()) -> int:
        """First the operator's places (typed coordinates), then every Special place in list
        order (the operator names them 1, 2, ... END) as the reserve, until today's
        plunders are used up."""
        r = self.r
        done = self.run_places(places, left) if places else 0
        seen: set = set()
        for _ in range(20):
            if done >= left:
                break
            row = self.next_bookmark(seen)
            if row is None:
                if not seen:
                    r.log.append("bounty-plądrowanie: brak ulubionych w „Special” (dodaj miejsca w grze)")
                break
            key, state, title, go = row
            seen.add(key)
            name = f"„{title}” #{state}" if title else f"#{state}"
            if not self._state_ok(state):
                r.log.append(f"ulubione {name}: zasady nie pozwalają — pomijam")
                continue
            img = r.frame()
            r._click(img, go, what=f"GO (ulubione {name})")
            time.sleep(3.0)
            done += self._area(state, left - done)
            if _norm(title) == "end":
                break
        return done

    def _area(self, state: int, left: int) -> int:
        r = self.r
        img = r.frame()
        if img is None:
            return 0
        W, H = img.size
        icons = self._overview(img, first=True)
        r.log.append(f"#{state}: złotych ikon bounty {len(icons)}")
        done, tried = 0, 0
        while icons and done < left and tried < 6:
            tried += 1
            if self._one(state, icons[0]):
                done += 1
            img = r.frame()
            if img is None:
                break
            icons = self._overview(img)[tried:]                 # back to the overview: icons moved, look again
        home_view(r)                                            # zoomed out: Headquarters -> magnifier again
        return done

    def _overview(self, img, first: bool = False) -> list:
        """Zoom out to where the bounty icons show; returns the orange icons.
        From the place's default zoom -11 (as the operator), then +3 / -6 when nothing is seen."""
        r = self.r
        W, H = img.size
        if not first:
            r.v.wheel_at(img, (W / 2, H / 2), 4)          # after a popup the map is closer: a step back in
            time.sleep(0.8)
            img = r.frame() or img
        r.v.wheel_at(img, (W / 2, H / 2), ZOOM_OUT if first else ZOOM_OUT + 4)
        time.sleep(1.5)
        for step in (0, 3, -6):
            if step:
                img = r.frame() or img
                r.v.wheel_at(img, (W / 2, H / 2), step)
                time.sleep(1.2)
            img = r.frame()
            icons = orange_icons(img) if img is not None else []
            if icons:
                return icons
        return []

    def _one(self, state: int, spot) -> bool:
        from peva.hands.recover import popup_close
        r = self.r
        img = r.frame()
        r._click(img, spot, what="złota ikona bounty")
        time.sleep(1.8)
        img = r.frame()
        if img is None:
            return False
        words = self._words(img)
        if any(_norm(w.text).startswith("zoom") for w in words) and any(_norm(w.text) == "confirm" for w in words):
            # the game's one-time "Plunder Mission" explanation: tick "Don't remind me again", Confirm
            dr = next((w for w in words if _norm(w.text) == "don't" or _norm(w.text).startswith("don")), None)
            if dr is not None:
                r._click(img, (dr.x - 14 * img.width / 1280, dr.cy), what="„Don't remind me again”")
                time.sleep(0.5)
            c = next(w for w in words if _norm(w.text) == "confirm")
            r._click(img, (c.cx, c.cy), what="Confirm (objaśnienie plądrowania)")
            time.sleep(1.2)
            img = r.frame()
            if img is None:
                return False
            words = self._words(img)
            if popup_box(img) is None and not any(_norm(w.text) == "select" for w in words):
                r._click(img, spot, what="złota ikona bounty (jeszcze raz)")
                time.sleep(1.8)
                img = r.frame()
                words = self._words(img) if img is not None else []
        if any(_norm(w.text) == "select" for w in words):
            # several things on one spot ("Select"): a bounty mission line (never "Lv.4 Saga
            # Zombie" and the like), preferably the one whose small icon is orange
            from peva.hands.routines import NOT_TARGETS, select_lines
            lines = [ln for ln in select_lines(words)
                     if not any(_norm(t).startswith(NOT_TARGETS) for t in ln[0].split())]
            pick = None
            for text, (cx, cy), first in lines:
                px = img.convert("RGB").getpixel((max(0, int(first.x - 12 * img.width / 1280)), int(cy)))
                if px[0] > 200 and 90 < px[1] < 170 and px[2] < 90:
                    pick = first
                    break
            if pick is None and len(lines) == 1:
                pick = lines[0][2]
            if pick is None:
                r.log.append("bounty: w menu „Select” nie ma złotej misji — zamykam")
                x = popup_close(img)
                if x is not None:
                    r._click(img, x, what="zamknięcie Select")
                return False
            r._click(img, (pick.cx, pick.cy), what=f"misja „{pick.text}”")
            time.sleep(1.8)
            img = r.frame()
        box = popup_box(img) if img is not None else None
        if img is not None and not_bounty(self._words(img)):
            # 12.10 12:32: the click hit a city ("Lv.6 Pound Town", Owner, Capture Buff) -- close, never act
            r.log.append("bounty: to nie jest bounty (miasto/baza) — zamykam")
            x = popup_close(img)
            r._click(img, x if x is not None else (0.15 * img.width, 0.5 * img.height), what="zamknięcie okienka miasta")
            time.sleep(0.8)
            return False
        if box is None:
            r.log.append("bounty: nie widzę okienka misji")
            r.failure = (img, self._words(img) if img is not None else [], "bounty — okienko")
            return False
        x0, y0, x1, y1 = box
        sx = img.width / 1280
        cx = (x0 + x1) / 2
        words = self._words(img)
        title = " ".join(w.text for w in words if y0 <= w.cy <= y0 + 30 * sx)
        bubble = [w for w in words if re.fullmatch(r"[0-3]\s*/\s*3", w.text.replace(" ", "")) and abs(w.cx - cx) < 60 * sx]
        if bubble and bubble[0].text.replace(" ", "").startswith("3/"):
            r.log.append(f"bounty „{title}”: już 3/3 — pomijam")
            return False
        # the state: clicking the icon centres the map on it, and the top-left label
        # ("State #769") names the state shown. Must match the bookmark and the rules.
        got = map_state(self.ev._box(img, (0, 0, 0.2 * img.width, 0.2 * img.height), 2))
        if got is None or got != state or not self._state_ok(got):
            r.log.append(f"bounty „{title}”: stan na mapie {got or '?'} (ulubione #{state}) — nie atakuję")
            x = popup_close(img)
            if x is not None:
                r._click(img, x, what="zamknięcie okienka")
            return False
        words = self._words(img) if img is not None else []
        pl = next((w for w in words if _norm(w.text) == "plunder" and w.cy > y1), None)
        swords = (pl.cx, pl.cy - 22 * sx) if pl is not None else (cx, y1 + 100 * sx)
        if not self.live:
            r.log.append(f"[próba] splądrowałabym „{title}” w #{got} (Plunder w {swords[0]:.0f},{swords[1]:.0f})")
            return False
        r._click(img, swords, what=f"Plunder (bounty #{got})")
        time.sleep(2.0)
        img = r.frame()
        words = self._words(img) if img is not None else []
        c = next((w for w in words if _norm(w.text).startswith("congratulation")), None)
        if c is None:
            r.log.append(f"bounty #{got}: po Plunder nie ma nagród — limit albo już zabrane")
            return False
        r._click(img, (c.cx, c.cy), what="zamknięcie nagród")
        time.sleep(1.0)
        self.ev.s.add("bounty_plunders")
        r.log.append(f"splądrowane bounty „{title}” w #{got}")
        return True


def plunder_run(routines, events, root, places=()) -> str:
    st = events.s
    left = PLUNDER_PER_DAY - int(st.get("bounty_plunders") or 0)
    if left <= 0:
        return "bounty-plądrowanie: dziś już 5/5"
    bp = BountyPlunder(routines, events, root)
    try:
        n = bp.run(left, places)
        return f"bounty-plądrowanie: {n}" + ("" if bp.live else " (tryb próbny — tylko zapis w dzienniku)")
    finally:
        _leave(routines)
        home_view(routines)
        to_home_base(routines)            # never stay on another state's map
        routines.back_to_chat()
