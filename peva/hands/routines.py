"""Longer in-game chores: a few screens deep, then back to the chat.

Each step: OCR a fresh frame -> find ONE expected label -> click it ->
wait until the expected next screen shows. Anything unexpected -> stop and
go back. Never pressed: anything with diamonds or money (Purchase, Buy,
Worth US$, diamond Donate), Delete, and the "Use" of resource items - more
resources in the base only invite others to raid it.

  gifts: Alliance -> Alliance Gifts -> Claim All (Common, then Rare)
  mail:  Mail -> System -> Claim All, Alliance -> Claim All
  gather: World map -> magnifier -> resource type + level -> Search ->
          the found tile (screen centre) -> Gather -> squad 2 or 3 -> March.
          Squad 1 always stays home (defence); a squad without "zz" (with a
          timer) is out and is never sent again.
"""
from __future__ import annotations

import re
import time

from PIL import Image

from peva.hands.recover import CHAT_STRIP, popup_close
from peva.hands.verify import Word, _norm, back_arrow_fixed, back_button, find, in_conversation, on_list

DANGER = ("purchase", "buy", "worth", "us", "delete", "use", "recharge", "pay")


def _near_danger(words, spot, radius: float = 70.0) -> bool:
    for w in words:
        n = _norm(w.text)
        if (n in DANGER or "$" in w.text) and abs(w.cx - spot[0]) < radius and abs(w.cy - spot[1]) < radius:
            return True
    return False


# words of windows that are NOT the search panel but show "Mine"/"Mining" (09.12: the bot
# clicked the gold mines of Mines Melee taking them for the search carousel)
NOT_SEARCH = ("Detect", "Melee", "Attempts", "History", "Points", "Chances", "Personal", "Missions")


def has(words, *labels: str) -> bool:
    """Any of the labels on screen (OCR may glue a badge to a word: "System1")."""
    keys = [_norm(x) for x in labels]
    return any(_norm(w.text).startswith(k) for w in words for k in keys if k)


def side_button(words, label: str, W: int, H: int) -> tuple[float, float] | None:
    """Right-edge buttons of base / map ("Alliance", "Mail"): the label under the icon."""
    hits = [w for w in find(words, label) if w.cx > 0.88 * W and w.cy > 0.6 * H]
    if len(hits) != 1:
        return None
    w = hits[0]
    return w.cx, w.cy - 1.4 * w.h          # the icon above the label


def claim_all(words, H: int) -> tuple[float, float] | None:
    """The green "Claim All" at the bottom of a list."""
    for c in find(words, "Claim"):
        if c.cy < 0.8 * H:
            continue
        if any(abs(a.cy - c.cy) < c.h and 0 < a.x - c.x < 6 * c.h for a in find(words, "All")):
            spot = (c.cx + c.w * 0.6, c.cy)
            return None if _near_danger(words, spot) else spot
    return None


def label(words, text: str, H: int, top: float = 0.0, bottom: float = 1.0) -> Word | None:
    key = _norm(text)
    hits = [w for w in words if _norm(w.text).startswith(key) and len(_norm(w.text)) <= len(key) + 2
            and top * H <= w.cy <= bottom * H]
    return hits[0] if len(hits) == 1 else None


class Routines:
    def __init__(self, verifier, scene, frame, panel: tuple[int, int]) -> None:
        self.v = verifier          # Verifier (clicks with checks; OCR via verifier.ocr_words)
        self.scene = scene         # () -> "CZAT" | "BAZA" | "MAPA" | None, from the eyes
        self.frame = frame         # () -> fresh full frame
        self.panel = panel         # (x0, x1) px of the centre panel (chat, alliance, mail)
        self.log: list[str] = []
        self.v.look_s = max(self.v.look_s, 4.0)    # panels slide in slower than chat menus
        self.failure = None                         # (image, words, what) where a step got stuck

    # -- small steps ------------------------------------------------------------
    def _look(self):
        """Fresh frame + OCR of the centre panel, enlarged (button labels are
        stylised white text on dark buttons; a full-screen read misses them)."""
        img = self.frame()
        return (img, self.v._read(img)) if img is not None else (None, [])

    def _click(self, img, spot, expect=None, what: str = "") -> bool:
        ok = self.v.click_tab(img, spot, expect or (lambda w, h: True))
        if not ok:
            self.log.append(f"{what}: " + ("; ".join(self.v.log) or "nie wyszło"))
        time.sleep(0.6)
        return ok

    def _drag(self, img, start, end, what: str = "") -> bool:
        ok = self.v.drag(img, start, end)
        if not ok:
            self.log.append(f"{what}: " + ("; ".join(self.v.log) or "nie wyszło"))
        time.sleep(0.8)
        return ok

    def to_base(self) -> bool:
        tried: list = []                  # spots already tapped that changed nothing
        for _ in range(5):
            img0 = self.frame()
            w0 = self.v.ocr_words(img0) if img0 is not None else []
            if img0 is not None:
                # a battle's result ("VICTORY" / "DEFEAT" ... "Continue", 10.12 04:52 read as
                # "•Cöiitinue"): its Continue closes it
                cont = next((w for w in w0 if w.cy > 0.6 * img0.height and _norm(w.text).endswith("nue")
                             and len(_norm(w.text)) <= 11), None)
                if cont is not None and any(_norm(w.text) in ("victory", "defeat", "rewards", "dmg") for w in w0):
                    self._click(img0, (cont.cx, cont.cy), what="Continue (koniec walki)")
                    time.sleep(1.5)
                    continue
                if any(_norm(w.text) in ("x2", "skip") for w in w0 if w.cy > 0.75 * img0.height and w.cx > 0.85 * img0.width):
                    time.sleep(3.0)                     # a battle still on: it ends by itself
                    continue
            if img0 is not None and any(_norm(w.text).startswith("others") for w in w0 if w.cy > 0.9 * img0.height):
                # the trucks screen (Others' Trucks / My Truck): its back arrow bottom-left
                self._click(img0, (0.019 * img0.width, 0.95 * img0.height), what="wyjście z trucków")
                time.sleep(1.2)
                continue
            if img0 is not None and search_panel_open(img0, w0):
                # the map search / bookmarks panel: a tap on the grass above it closes it
                self._click(img0, (GRASS[0] * img0.width, GRASS[1] * img0.height), what="zamknięcie wyszukiwania")
                time.sleep(1.0)
                continue
            if img0 is not None and mission_panel_open(img0, w0):
                # a bounty mission's panel (no X): a tap on the grass beside it closes it
                self._click(img0, (GRASS[0] * img0.width, GRASS[1] * img0.height), what="zamknięcie misji bounty")
                time.sleep(1.0)
                continue
            if self.scene() in ("BAZA", "MAPA"):
                return True
            img, words = self._look()
            if img is None:
                return False
            if self.scene() == "CZAT" or on_list(words, img.height) or in_conversation(words, img.height):
                # any chat tab (Duel, World…): its own back arrow; on a farm (no chat panel set)
                # the arrow sits bottom-left of the chat window (09.12 23:31: "don't know how")
                spot = back_button(img, self.panel) or back_arrow_fixed(img)
            elif any(_norm(w.text).startswith("congrat") for w in words):
                # "Congratulations!" (a reward, e.g. a chopper claimed by the tap on it, 15.12
                # 01:43): no X - a tap anywhere closes it; tap on the title (plain text)
                c = next(w for w in words if _norm(w.text).startswith("congrat"))
                spot = (c.cx, c.cy)
            else:
                # a popup's X, else a panel's round back arrow (the VIP shop has no X, 09.12)
                # (09.12 03:08: a false "X" under the VIP 6 emblem was tapped again and again)
                x = popup_close(img)
                if x is not None and any(abs(x[0] - a) < 15 and abs(x[1] - b) < 15 for a, b in tried):
                    x = None
                W = img.width
                spot = x or back_button(img, self.panel) or \
                    back_button(img, (int(0.37 * W), int(0.63 * W))) or \
                    back_arrow_fixed(img)          # tinted red by an attack (Personal Intel)
            if spot is None and any(_norm(w.text) in ("kill", "recommended") for w in words):
                # a zombie's popup on the map ("Kill Reward", "Recommended Power"): no X -- a tap
                # on the grass beside it closes it (09.12 the gathering stopped on a Boomer's popup)
                spot = (GRASS[0] * img.width, GRASS[1] * img.height)
            if spot is None:
                # the zoomed-out state view (10.12 15:59: houses with level numbers only, a
                # legend top left, "Headquarters" bottom right): its Headquarters button
                more = words
                try:
                    from farm import gpu_ocr
                    more = words + gpu_ocr.words(img)
                except Exception:  # noqa: BLE001
                    pass
                hq = next((w for w in more if _norm(w.text) == "headquarters" and w.cx > 0.85 * img.width
                           and w.cy > 0.85 * img.height), None)
                nums = [w for w in words if (w.text or "").strip().isdigit()]
                if hq is not None or (len(nums) >= 12 and len(nums) >= 0.8 * len(words)) or \
                        sum(1 for w in more if _norm(w.text) in ("alliancetp", "rules", "creep")) >= 2:
                    spot = (hq.cx, hq.cy - 0.03 * img.height) if hq is not None else \
                        (WORLD_BUTTON[0] * img.width, WORLD_BUTTON[1] * img.height)
                    self._click(img, spot, what="Headquarters (oddalona mapa stanu)")
                    tried.append(spot)
                    time.sleep(2.0)
                    continue
            if spot is None:
                self.log.append("nie wiem, jak wyjść do bazy")
                self.failure = self.failure or (img, words, "powrót do bazy — nieznany ekran")
                return False
            self._click(img, spot, what="wyjście do bazy")
            tried.append(spot)
            time.sleep(1.0)
        return self.scene() in ("BAZA", "MAPA")

    def back_to_chat(self) -> bool:
        for _ in range(4):
            sc = self.scene()
            if sc == "CZAT":
                return True
            img, words = self._look()
            if img is None:
                return False
            if sc in ("BAZA", "MAPA"):
                spot = (CHAT_STRIP[0] * img.width, CHAT_STRIP[1] * img.height)
            else:
                spot = back_button(img, self.panel) or popup_close(img)
            if spot is None:
                self.log.append("nie wiem, jak wrócić do czatu")
                return False
            self._click(img, spot, what="powrót do czatu")
            time.sleep(1.2)
        return self.scene() == "CZAT"

    def _side_words(self, img):
        """OCR of the right-edge column only, enlarged x3: the labels under
        the side icons are tiny and get lost in a full-screen read."""
        W, H = img.size
        x0, y0 = int(0.88 * W), int(0.6 * H)
        crop = img.crop((x0, y0, W, H))
        crop = crop.resize((crop.width * 2, crop.height * 2))   # x3 made Windows OCR return nothing
        return [Word(w.text, x0 + w.x / 2, y0 + w.y / 2, w.w / 2, w.h / 2) for w in self.v.ocr_words(crop)]

    def _open_side(self, name: str, expect) -> bool:
        img = self.frame()
        spot = None
        if img is not None:
            spot = side_button(self._side_words(img), name, img.width, img.height)
            if spot is None and self.scene() in ("BAZA", "MAPA"):
                # the game's fixed place for these buttons on base and map (1280x720 layout)
                spot = {"Alliance": (0.981, 0.752), "Mail": (0.981, 0.818)}.get(name)
                if spot:
                    spot = (spot[0] * img.width, spot[1] * img.height)
                    self.log.append(f"{name}: napisu nie odczytałam, klikam w stałe miejsce")
        if spot is None:
            self.log.append(f"nie widzę przycisku {name}")
            return False
        return self._click(img, spot, expect, name)

    def _claim(self, where: str) -> int:
        img, words = self._look()
        spot = claim_all(words, img.height) if img is not None else None
        if spot is None:
            self.log.append(f"{where}: nie ma „Claim All”")
            return 0
        if not self._click(img, spot, what=f"Claim All ({where})"):
            return 0
        time.sleep(1.2)
        self._dismiss_rewards()
        return 1

    def _dismiss_rewards(self) -> None:
        """"Congratulations!" over the list after claiming: a tap anywhere
        closes it - tap on the title itself (plain text, nothing under it)."""
        for _ in range(3):
            img, words = self._look()
            if img is None:
                return
            c = next((w for w in words if _norm(w.text).startswith("congratulation")), None)
            if c is not None:
                self._click(img, (c.cx, c.cy), what="zamknięcie „Congratulations”")
                time.sleep(0.8)
                continue
            rec = next((w for w in words if _norm(w.text) == "record"), None)
            if rec is not None and has(words, "personal", "valiant", "damage"):
                # "New Record" after a Furylord attack (03.12 10:18: it covered the shop) -> Confirm
                ok = next((w for w in words if _norm(w.text) == "confirm"), None)
                spot = (ok.cx, ok.cy) if ok is not None else popup_close(img) or \
                    (rec.cx - 0.03 * img.width, rec.cy + 0.183 * img.height)
                self._click(img, spot, what="zamknięcie „New Record”")
                time.sleep(0.8)
                continue
            if claim_all(words, img.height) is None and not has(words, "Common", "Rare", "System", "Report"):
                x = popup_close(img)                 # some other reward window with a close X
                if x is not None:
                    self._click(img, x, what="zamknięcie nagrody")
                    time.sleep(0.8)
                    continue
            return

    def _tab(self, text: str, top: float = 0.0, bottom: float = 0.4) -> bool:
        img, words = self._look()
        if img is None:
            return False
        key = _norm(text)
        # the tab is the topmost hit: mails in the list are titled "System ...", "Alliance ..." too
        # (label() wants exactly one hit, so with such mails it saw no tab at all)
        hits = [w for w in words if _norm(w.text).startswith(key) and len(_norm(w.text)) <= len(key) + 2
                and top * img.height <= w.cy <= bottom * img.height]
        w = min(hits, key=lambda w: w.cy) if hits else None
        if w is None and text in MAIL_TAB_DX:
            # Mail: the SELECTED tab has white text on a light tab (OCR misses it) and
            # "Alliance" comes out as "AlliaiÄCe" (03.12) -> place it from "Report"/"Jungle"
            sx = img.width / 1280
            ref = next((v for v in words if _norm(v.text) in ("report", "jungle")
                        and v.cy < 0.15 * img.height), None)
            if ref is not None:
                base = ref.cx - (55 * sx if _norm(ref.text) == "jungle" else 0)
                self.log.append(f"zakładka {text}: napisu nie odczytałam — klikam jej miejsce obok „{ref.text}”")
                return self._click(img, (base + MAIL_TAB_DX[text] * sx, ref.cy), what=f"zakładka {text}")
        if w is None:
            self.log.append(f"nie widzę zakładki {text}")
            self.failure = self.failure or (img, words, f"zakładka {text}")
            return False
        return self._click(img, (w.cx, w.cy), what=f"zakładka {text}")

    def _back_out(self, times: int) -> None:
        self._dismiss_rewards()
        for _ in range(times):
            if self.scene() in ("BAZA", "MAPA"):
                return
            img, _ = self._look()
            spot = back_button(img, self.panel) if img is not None else None
            if spot is None:
                return
            self._click(img, spot, what="wstecz")

    # -- routines -----------------------------------------------------------------
    def alliance_gifts(self) -> int:
        """Claimed lists (0-2). Always ends back in the chat."""
        got = 0
        try:
            if not self.to_base():
                return 0
            if not self._open_side("Alliance", lambda w, h: has(w, "Gifts", "Techs", "Members")):
                return 0
            img, words = self._look()
            g = label(words, "Gifts", img.height, 0.3, 0.95) if img is not None else None
            spot = (g.cx, g.cy) if g is not None else None
            if spot is None and img is not None and has(words, "Techs", "Wars", "Members", "Rankings"):
                # the alliance panel's fixed layout: "Alliance Gifts" is the right button of the 2nd row
                x0, x1 = self.panel
                spot = (x0 + 0.81 * (x1 - x0), 0.638 * img.height)
                self.log.append("Alliance Gifts: napisu nie odczytałam, klikam w stałe miejsce")
            if spot is None or not self._click(img, spot, lambda w, h: has(w, "Common", "Rare", "Claim"),
                                               "Alliance Gifts"):
                self.log.append("nie otworzyłam Alliance Gifts")
                return 0
            got += self._claim("Common")
            if self._tab("Rare", 0.2, 0.6):
                got += self._claim("Rare")
            return got
        finally:
            self._back_out(3)
            self.back_to_chat()

    def mail(self) -> int:
        got = 0
        try:
            if not self.to_base():
                return 0
            if not self._open_side("Mail", lambda w, h: has(w, "System", "Report", "Jungle", "Favorite", "Batch")):
                return 0
            for tab in ("System", "Alliance"):
                if self._tab(tab, 0.0, 0.3):
                    got += self._claim(tab)
            return got
        finally:
            self._back_out(3)
            self.back_to_chat()


MAIL_TAB_DX = {"Alliance": 110, "System": 165}   # Mail tabs: px @1280 right of "Report"


# -- gathering -----------------------------------------------------------------
RESOURCES = ["Farmland", "Lumberyard"]          # food and wood: what the city needs most
CAROUSEL = ["Zombie", "Boomer", "Farmland", "Lumberyard", "Power", "Mining"]
WORLD_BUTTON = (0.982, 0.95)        # base: bottom-right "World"
MAGNIFIER = (0.017, 0.812)          # world map: left column search button
LEVEL_BTN_DX = 0.0836              # search panel: "-" / "+" are this far left/right of "Search" (x)
SQUAD_X = 0.977                     # world map: squad column at the right edge
SQUAD_Y = {1: 0.518, 2: 0.574, 3: 0.630}
CAROUSEL_STEP = 0.0742              # search panel: distance between carousel items (x, ~95 px @1280)
MARCH_SQUAD_OFFSET = {1: (164, -155), 2: (164, -115), 3: (164, -75)}   # from the "March" button (px @1280)


def march_button(img):
    """The march window's blue "March" button found by its look (OCR often
    misses its small label): a ~106x32 blue bar with the orange gear square
    right of it. Returned as a Word at the button's centre."""
    import cv2
    import numpy as np
    W, H = img.size
    sx = W / 1280
    x0, y0, x1, y1 = int(0.35 * W), int(0.55 * H), int(0.6 * W), int(0.82 * H)
    a = np.asarray(img.convert("RGB"))
    hsv = cv2.cvtColor(a[y0:y1, x0:x1], cv2.COLOR_RGB2HSV)
    m = ((hsv[..., 0] >= 100) & (hsv[..., 0] <= 118) & (hsv[..., 1] > 110) & (hsv[..., 2] > 140)).astype(np.uint8)
    n, _, st, cents = cv2.connectedComponentsWithStats(m, 8)
    for i in range(1, n):
        w, h = st[i, 2], st[i, 3]
        if not (85 * sx <= w <= 130 * sx and 24 * sx <= h <= 40 * sx):
            continue
        cx, cy = x0 + cents[i][0], y0 + cents[i][1]
        gx, gy = int(cx + 94 * sx), int(cy)
        r = int(12 * sx)
        g = cv2.cvtColor(a[max(0, gy - r):gy + r, max(0, gx - r):gx + r], cv2.COLOR_RGB2HSV)
        if g.size and ((g[..., 0] >= 10) & (g[..., 0] <= 30) & (g[..., 1] > 120) & (g[..., 2] > 170)).mean() > 0.15:
            return Word("March", cx - 20 * sx, cy - 7 * sx, 40 * sx, 14 * sx)
    return None


# taps beside a creep standing on the found field (fractions of the screen from its centre)
TILE_EDGE_TAPS = ((0.035, 0.045), (-0.035, 0.045), (0.0, 0.07))


def creep_popup(words) -> bool:
    """A creep's popup, not the field's: Season 2 Frostbane / Snow Leopard ("Today's Claims",
    "Required Virus Resistance", "Team Up") or a zombie's "Kill Reward"."""
    t = "".join(_norm(w.text) for w in words)
    return any(k in t for k in ("todaysclaims", "claims", "virusresistance", "frostbane", "snowleopard",
                                "killreward", "recommendedpower"))


def selected_squad(img, march, offsets=None) -> int | None:
    """Which squad the march window has selected: the one framed by the
    yellow corner brackets (all four corners yellow). None = can't tell."""
    import numpy as np
    a = np.asarray(img.convert("RGB")).astype(int)
    sx = img.width / 1280
    framed = []
    for n, (ox, oy) in (offsets or MARCH_SQUAD_OFFSET).items():
        cx, cy = march.cx + ox * sx, march.cy + oy * sx
        corners = 0
        for dx in (-24, 24):
            for dy in (-24, 24):
                x, y = int(cx + dx * sx), int(cy + dy * sx)
                k = int(8 * sx)                    # tolerant: button centre vs. label centre differ a few px
                sub = a[max(0, y - k):y + k, max(0, x - k):x + k]
                if sub.size and ((sub[..., 0] > 200) & (sub[..., 1] > 140) & (sub[..., 2] < 90)).any():
                    corners += 1
        if corners == 4:
            framed.append(n)
    return framed[0] if len(framed) == 1 else None


def carousel_match(text: str, name: str) -> bool:
    """A carousel label, also when cut or split by the selection brackets
    ("Farml" + "nd", "Lumberya"): at least 4 letters that start the name."""
    n, k = _norm(text), _norm(name)
    # 3 letters are enough: "Zom", "Boo", "Far", "Lum", "Pow", "Min" are all different
    return len(n) >= 3 and (k.startswith(n) or n.startswith(k))


def select_lines(words):
    """The game's "Select" list (several things on one map spot): its lines below the
    title, as [(text, (x, y), first word)] top to bottom."""
    title = next((w for w in words if _norm(w.text) == "select"), None)
    if title is None:
        return []
    rows: list[list] = []
    for w in sorted((w for w in words if w.cy > title.cy + title.h and abs(w.cx - title.cx) < 260),
                    key=lambda w: w.cy):
        if rows and abs(rows[-1][0].cy - w.cy) < 0.6 * w.h:
            rows[-1].append(w)
        else:
            rows.append([w])
    out = []
    for row in rows:
        row.sort(key=lambda w: w.x)
        out.append((" ".join(w.text for w in row), (sum(w.cx for w in row) / len(row), row[0].cy), row[0]))
    return out


NOT_TARGETS = ("lv", "zombie", "saga", "boomer", "resource", "farm", "lumber", "mill", "mine", "oil")


def left_icon(img, name: str):
    """The map's left button column changes (icons come and go): find the "truck" /
    "bounty" button by its picture. (x, y) or None."""
    import cv2
    import numpy as np
    from pathlib import Path
    t = Path(__file__).with_name("templates") / f"left_{name}.png"
    try:
        tpl = np.asarray(Image.open(t).convert("L"))
    except OSError:
        return None
    W, H = img.size
    sx = W / 1280
    if abs(sx - 1) > 0.02:
        tpl = cv2.resize(tpl, (round(tpl.shape[1] * sx), round(tpl.shape[0] * sx)))
    x0, y0, x1, y1 = 0, int(0.45 * H), int(0.06 * W), int(0.86 * H)
    reg = np.asarray(img.convert("L").crop((x0, y0, x1, y1)))
    res = cv2.matchTemplate(reg, tpl, cv2.TM_CCOEFF_NORMED)
    _, best, _, at = cv2.minMaxLoc(res)
    if best < 0.7:
        return None
    return x0 + at[0] + tpl.shape[1] / 2, y0 + at[1] + tpl.shape[0] / 2


GRASS = (0.88, 0.2)          # map above the search panel, right of the chat column


def search_panel_open(img, words) -> bool:
    """The magnifier's panel (Zombie / Boomer / Farmland ..., "Chance to Obtain", Search)."""
    H = img.height
    keys = {_norm(w.text) for w in words if w.cy > 0.6 * H}
    return "search" in keys and bool(keys & {"chance", "obtain", "zombie", "boomer", "farmland"})


GEAR_FROM_MARCH = 93               # the quick march popup's gear, right of March (px @1280, 15.12)
SOLDIER_FROM_MARCH = (-12, -47)    # the squad window's "Soldier" tab, from its March (15.12: (719, 632) / (731, 679))


def r_words(r, img) -> list:
    """Windows OCR and the graphics card on a whole frame."""
    out = list(r.v.ocr_words(img))
    try:
        from farm.freebies import Freebies
        out += Freebies.gpu(img)
    except Exception:  # noqa: BLE001
        pass
    return out


def green_button(img, x: float, y: float) -> bool:
    """The march window's green "Select All" / "Clear" (15.12: hue ~47, sat ~87 in OpenCV)."""
    import cv2
    import numpy as np
    sx = img.width / 1280
    a = np.asarray(img.convert("RGB").crop((int(x - 60 * sx), int(y - 14 * sx), int(x + 60 * sx), int(y + 14 * sx))))
    if a.size == 0:
        return False
    hsv = cv2.cvtColor(a, cv2.COLOR_RGB2HSV).reshape(-1, 3)
    g = (hsv[:, 0] >= 33) & (hsv[:, 0] <= 75) & (hsv[:, 1] >= 60) & (hsv[:, 2] >= 110)
    return float(g.mean()) >= 0.4            # the white label covers part of it


def mission_panel_open(img, words) -> bool:
    """A bounty mission's panel over the map (Rewards, Conditions, Lineup, Select Hero,
    "Quick Deploy" / "Dispatch"): it has no X. Left open when the heroes did not fit the
    conditions (15.12 03:11 / 05:06 / 07:02: "don't know how to get back to the base")."""
    H = img.height
    keys = {_norm(w.text) for w in words}
    bottom = {_norm(w.text) for w in words if w.cy > 0.85 * H}
    return bool(bottom & {"dispatch", "quick", "deploy"}) and \
        len(keys & {"conditions", "lineup", "line", "select", "hero", "rewards"}) >= 2


def sleeping(img, tx: float, ty: float) -> bool:
    """The idle "zz" above-right of a squad's face in the march window (busy squads have a timer
    under the face and no zz)."""
    import numpy as np
    sx = img.width / 1280
    a = np.asarray(img.convert("RGB").crop((int(tx + 6 * sx), int(ty - 26 * sx), int(tx + 30 * sx),
                                            int(ty - 6 * sx)))).astype(int)
    return a.size > 0 and (a.min(axis=2) > 225).mean() > 0.04


def stock_value(text: str) -> float | None:
    """ "420.5M" -> 420500000; "42.4K", "1.2B"; plain numbers (the power) -> None."""
    m = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*([KMBkmb])\s*", text or "")
    if not m:
        return None
    return float(m.group(1).replace(",", ".")) * {"k": 1e3, "m": 1e6, "b": 1e9}[m.group(2).lower()]


def fmt_stock(v: float) -> str:
    return f"{v / 1e9:.1f}B" if v >= 1e9 else f"{v / 1e6:.1f}M" if v >= 1e6 else f"{v / 1e3:.0f}K"


def least_first(kinds: list[str], stock: dict, n: int) -> list[str]:
    """n squads: each to the kind that would still be the lowest (a squad counts as ~3 %
    of the mean stock), so two close stocks share and a far lower one gets them all."""
    known = [k for k in kinds if k in stock]
    if not known:
        return [kinds[i % len(kinds)] for i in range(n)]
    have = {k: stock[k] for k in known}
    step = 0.03 * sum(have.values()) / len(have)
    out = []
    for _ in range(n):
        k = min(have, key=have.get)
        out.append(k)
        have[k] += step
    return out


def squad_busy(words) -> bool:
    """A squad slot read: digits = a timer = the squad is out."""
    return any(any(ch.isdigit() for ch in w.text) for w in words)


class Gatherer:
    def __init__(self, routines: "Routines") -> None:
        self.r = routines

    def _ocr_box(self, img, box, scale: int = 2):
        x0, y0, x1, y1 = (int(v) for v in box)
        crop = img.crop((x0, y0, x1, y1)).resize(((x1 - x0) * scale, (y1 - y0) * scale))
        words = self.r.v.ocr_words(crop)
        if not words:
            # Windows OCR now and then returns nothing (busy with the eyes' read at the same moment)
            time.sleep(0.4)
            words = self.r.v.ocr_words(crop)
        return [Word(w.text, x0 + w.x / scale, y0 + w.y / scale, w.w / scale, w.h / scale) for w in words]

    squads = (2, 3)            # which squads may gather (farm account: 1, 2, 3)

    def idle_squads(self, img) -> list[int]:
        W, H = img.size
        out = []
        for n in self.squads:
            cy = SQUAD_Y[n] * H
            box = (0.955 * W, cy - 0.01 * H, W, cy + 0.045 * H)
            # the timer ("1h21m") is often missed by one read (03.12): busy if either scale sees digits.
            # Free only with the "zz" next to the face (09.12: 1h25m / 5h4m unread -> sent "idle" squads)
            if not sleeping(img, SQUAD_X * W, cy):
                continue
            if not squad_busy(self._ocr_box(img, box)) and not squad_busy(self._ocr_box(img, box, 1)):
                out.append(n)
        return out

    def to_map(self) -> bool:
        r = self.r
        if not r.to_base():
            return False
        for _ in range(2):
            if r.scene() == "MAPA":
                return True
            img = r.frame()
            if img is None:
                return False
            if r.scene() == "BAZA":
                r._click(img, (WORLD_BUTTON[0] * img.width, WORLD_BUTTON[1] * img.height), what="World")
            # loading the map can take half a minute: the screen flickers between the base and clouds
            # (unknown). Wait for it; tap again only when the plain base stays for 10 s (the tap was lost).
            end = time.monotonic() + 40
            base_since = None
            while time.monotonic() < end:
                time.sleep(0.7)
                sc = r.scene()
                if sc == "MAPA":
                    return True
                if sc == "BAZA":
                    base_since = base_since or time.monotonic()
                    if time.monotonic() - base_since >= 10:
                        break
                else:
                    base_since = None
        r.log.append(f"mapa się nie pokazała (widzę: {r.scene() or 'nieznany ekran'})")
        return r.scene() == "MAPA"

    def open_search(self) -> bool:
        """Magnifier -> the search panel (type carousel + "Search"). The first
        tap is sometimes lost (map still settling after a window closed): tap again."""
        r = self.r
        for attempt in range(3):
            img = r.frame()
            if img is None:
                return False
            words = self._bottom_words(img)
            if has(words, *NOT_SEARCH):
                # another window is open (an event page): close it, then the magnifier
                spot = back_button(img, self.r.panel) or popup_close(img)
                if spot is None or attempt == 2:
                    break
                r._click(img, spot, what="zamknięcie okna (to nie wyszukiwanie)")
                time.sleep(1.2)
                continue
            if any(_norm(w.text) == "search" for w in words) or \
                    any(carousel_match(w.text, n) for w in words for n in CAROUSEL):
                return True
            if attempt == 2:
                break
            r._click(img, (MAGNIFIER[0] * img.width, MAGNIFIER[1] * img.height), what="lupa")
            time.sleep(1.5)
        r.log.append("lupa nie otworzyła wyszukiwania")
        r.failure = (img, words, "lupa — wyszukiwanie")
        return False

    def _bottom_words(self, img):
        W, H = img.size
        return self._ocr_box(img, (0.3 * W, 0.6 * H, 0.7 * W, H), 2)

    def _pick_type(self, target: str) -> bool:
        r = self.r
        for attempt in range(6):
            img = r.frame()
            if img is None:
                return False
            words = self._bottom_words(img)
            if has(words, *NOT_SEARCH):
                r.log.append("lista celów: na ekranie jest inne okno (wydarzenie) — nic tu nie klikam")
                r.failure = (img, words, "lista celów — inne okno")
                return False
            seen = {}
            H = img.height
            for w in words:
                if not 0.64 * H < w.cy < 0.76 * H:
                    continue                     # carousel labels only (not "Lv.6", "Search", ...)
                for name in CAROUSEL:
                    if carousel_match(w.text, name):
                        seen[name] = w
            if target in seen:
                w = seen[target]
                r._click(img, (w.cx, w.cy - 2.0 * w.h), what=target)
                return True
            ti = CAROUSEL.index(target)
            lo = seen.get(CAROUSEL[ti - 1]) if ti > 0 else None
            hi = seen.get(CAROUSEL[ti + 1]) if ti + 1 < len(CAROUSEL) else None
            if lo is not None and hi is not None:
                # the target is the selected item between its neighbours (its label hidden by the brackets)
                r._click(img, ((lo.cx + hi.cx) / 2, (lo.cy + hi.cy) / 2 - 2.0 * lo.h), what=target)
                return True
            if lo is not None or hi is not None:
                # only one neighbour read (the target's label cut by the panel edge): click next to the
                # neighbour only well inside the panel -- 09.12 a click beyond the edge hit empty space
                nb = lo if lo is not None else hi
                step = CAROUSEL_STEP * img.width * (1 if lo is not None else -1)
                x = nb.cx + step
                if 0.41 * img.width < x < 0.59 * img.width:
                    r._click(img, (x, nb.cy - 2.0 * nb.h), what=f"{target} (obok {CAROUSEL[ti - 1] if lo is not None else CAROUSEL[ti + 1]})")
                    return True
            if not seen:
                r.log.append("nie widzę listy celów wyszukiwania")
                r.failure = (img, words, "lista celów wyszukiwania")
                return False
            # bring the target into view: select the visible item nearest to it on its side (the
            # carousel moves to the selected one), never a tap on the empty edge of the panel
            right = ti > max(CAROUSEL.index(k) for k in seen)
            side = [k for k in seen if (CAROUSEL.index(k) < ti) == right]
            if side and attempt % 2 == 0:                 # (and a swipe in between, if that did not move it)
                k = max(side, key=CAROUSEL.index) if right else min(side, key=CAROUSEL.index)
                w = seen[k]
                r._click(img, (w.cx, w.cy - 2.0 * w.h), what=f"przewijanie listy: {k}")
            else:
                ref = next(iter(seen.values()))
                y = ref.cy - 2.0 * ref.h
                W = img.width
                a, b = (0.56 * W, y), (0.44 * W, y)
                r._drag(img, a if right else b, b if right else a,
                        "przewijanie listy " + ("w prawo" if right else "w lewo"))
            time.sleep(1.0)
        r.log.append(f"nie doszłam do {target} na liście")
        r.failure = (img, words, f"lista celów — szukam {target}")
        return False

    def _level(self, img) -> int | None:
        for w in self._bottom_words(img):
            t = w.text.replace(" ", "")
            if t.lower().startswith("lv"):
                digits = "".join(ch for ch in t[2:] if ch.isdigit())
                if digits:
                    return int(digits)
        return None

    def _set_level(self, want: int) -> None:
        r = self.r
        prev = None
        for _ in range(12):
            img = r.frame()
            if img is None:
                return
            lv = self._level(img)
            if lv is None or lv == want or lv == prev:
                if lv == prev and lv != want:
                    r.log.append(f"poziom nie zmienia się (Lv.{lv})")
                return
            prev = lv
            words = self._bottom_words(img)
            search = next((w for w in words if _norm(w.text) == "search"), None)
            if search is None:
                return
            # "-" and "+" sit left and right of the level bar, above "Search"
            dx = -LEVEL_BTN_DX * img.width if lv > want else LEVEL_BTN_DX * img.width
            r._click(img, (search.cx + dx, search.cy - 0.057 * img.height), what="poziom")
            time.sleep(0.3)

    def _max_level(self) -> int | None:
        """Press "+" until the level stops growing: the highest level this city can search."""
        r = self.r
        last = None
        for _ in range(12):
            img = r.frame()
            if img is None:
                return last
            lv = self._level(img)
            if lv is None or lv == last:
                return lv
            last = lv
            words = self._bottom_words(img)
            search = next((w for w in words if _norm(w.text) == "search"), None)
            if search is None:
                return lv
            r._click(img, (search.cx + LEVEL_BTN_DX * img.width, search.cy - 0.057 * img.height), what="poziom +")
            time.sleep(0.3)
        return last

    def send(self, squad: int, kind: str, level: int | None = None) -> bool:
        r = self.r
        img = r.frame()
        if img is None:
            return False
        if not self.open_search() or not self._pick_type(kind):
            return False
        top = level if level is not None else (self._max_level() or 6)
        for lv in (top, top - 1, top - 2):
            if lv < 1:
                break
            self._set_level(lv)
            img = r.frame()
            words = self._bottom_words(img) if img is not None else []
            search = next((w for w in words if _norm(w.text) == "search"), None)
            if search is None:
                r.log.append("nie widzę „Search”")
                return False
            r._click(img, (search.cx, search.cy), what="Search")
            time.sleep(2.0)
            img, words = r.frame(), []
            if img is None:
                return False
            words = r.v.ocr_words(img)
            if has(words, "Collectable", "Nearby"):
                r.log.append(f"{kind} lv{lv}: nic w pobliżu")
                continue
            # the found tile sits in the screen centre
            r._click(img, (img.width / 2, img.height / 2), what="pole")
            time.sleep(1.0)
            img = r.frame()
            if img is None:
                return False
            W, H = img.size
            # the tile's popup: a small "Gather" under a round pickaxe button, read enlarged
            words = self._ocr_box(img, (0.35 * W, 0.3 * H, 0.65 * W, 0.75 * H), 2)
            g = next((w for w in words if _norm(w.text) == "gather"), None)
            if g is None and creep_popup(words):
                # Season 2 (17.12, 5-min failures all day): a Frostbane / Snow Leopard stands on the
                # found tile and the centre tap opens the creep. The field's own edge, beside it.
                self._cancel_march(img)
                time.sleep(0.6)
                for dx, dy in TILE_EDGE_TAPS:
                    img = r.frame()
                    if img is None:
                        return False
                    r._click(img, (W / 2 + dx * W, H / 2 + dy * H), what="pole (obok potwora)")
                    time.sleep(1.0)
                    img = r.frame()
                    if img is None:
                        return False
                    words = self._ocr_box(img, (0.30 * W, 0.25 * H, 0.70 * W, 0.80 * H), 2)
                    g = next((w for w in words if _norm(w.text) == "gather"), None)
                    if g is not None:
                        break
                    self._cancel_march(img)
                    time.sleep(0.6)
            if g is None:
                gr = next((w for w in words if _norm(w.text).startswith("gatherer")), None)
                if gr is not None:
                    # "Gatherer: N/A" is in the popup; the button is under the popup's arrow
                    spot = (gr.cx + 0.016 * W, gr.cy + 0.212 * H)
                    r.log.append("napisu Gather nie odczytałam — klikam przycisk pod okienkiem pola")
                elif not words:
                    # nothing read at all: the found tile is in the centre, its Gather button just below it.
                    # The march window check below stops everything if this was not Gather.
                    spot = (W / 2, H / 2 + 0.07 * H)
                    r.log.append("okienka pola nie odczytałam — klikam pod środkiem ekranu")
                elif has(words, "Kill") or creep_popup(words):
                    # a zombie (Boomer...) walks on the found field: its "Kill Reward" popup opened instead
                    r.log.append(f"{kind} lv{lv}: na polu stoi zombie — szukam innego")
                    r.failure = r.failure or (img, words, f"{kind} lv{lv} — zombie na polu?")
                    self._cancel_march(img)
                    if not self.open_search() or not self._pick_type(kind):
                        return False
                    continue
                else:
                    r.log.append("nie ma „Gather” (pole zajęte albo coś innego)")
                    r.failure = (img, words, "okienko pola / Gather")
                    return False
            else:
                spot = (g.cx, g.cy - 1.6 * g.h)
            r._click(img, spot, what="Gather")
            time.sleep(1.2)
            img = r.frame()
            m = self._march_word(img) if img is not None else None
            if m is None:
                r.log.append("nie ma okna marszu")
                r.failure = (img, [], "okno marszu")
                return False                    # no window to close: a tap on the map could open a tile instead
            sx = img.width / 1280
            ox, oy = MARCH_SQUAD_OFFSET[squad]
            r._click(img, (m.cx + ox * sx, m.cy + oy * sx), what=f"oddział {squad}")
            time.sleep(0.8)
            img = r.frame()
            m = self._march_word(img) if img is not None else None
            if m is None:
                r.log.append("po wyborze oddziału zniknęło okno marszu")
                r.failure = (img, [], "okno marszu po wyborze oddziału")
                return False
            if selected_squad(img, m) != squad:
                # the window opens with squad 1 (the defence) selected: never march unless 2/3 is framed
                r.log.append(f"nie widzę zaznaczonego oddziału {squad} — nie wysyłam")
                self._cancel_march(img)
                return False
            sx = img.width / 1280
            ox, oy = MARCH_SQUAD_OFFSET[squad]
            tx, ty = m.cx + ox * sx, m.cy + oy * sx
            tbox = (tx - 32 * sx, ty + 8 * sx, tx + 32 * sx, ty + 27 * sx)                  # timer under the face
            tile = self._ocr_box(img, tbox) or self._ocr_box(img, tbox, 1)           # x3 often reads nothing
            no_zz = not squad_busy(tile) and not sleeping(img, tx, ty)
            if no_zz:
                # 11.12 04:01: squad 1 framed (gold brackets) and free ("z" next to the face,
                # no timer), but the brackets hide the "zz" from the check: the graphics card
                # reads the place under the face -- a timer there = out, nothing = free
                try:
                    from farm import gpu_ocr
                    crop = img.crop(tuple(int(v) for v in tbox))
                    crop = crop.resize((crop.width * 3, crop.height * 3))
                    seen = " ".join(t for t, _ in gpu_ocr.lines(crop))
                    no_zz = any(ch.isdigit() for ch in seen) or not gpu_ocr.ENABLED["on"] or gpu_ocr.engine() is None
                except Exception:  # noqa: BLE001 -- unsure: not sent
                    no_zz = True
            if squad_busy(tile) or no_zz:
                # the squad already gathers somewhere: a March would call it off its field
                r.log.append(f"oddział {squad} już coś zbiera ({' '.join(w.text for w in tile) or 'bez zz'}) — nie wysyłam")
                if r.failure is None:
                    r.failure = (img, tile, f"okno marszu — oddział {squad} bez zz")
                self._cancel_march(img)
                return False
            if self._full_squad(img, m):
                return True                   # sent full from the squad's own window
            r._click(img, (m.cx, m.cy), what="March")
            time.sleep(1.5)
            return True
        return False

    def _full_squad(self, img, m) -> bool:
        """The quick march popup ("Troop Capacity 762/2,520", March, a gear) has no "Select
        All" (15.12 19:31): when the squad is not full, the gear opens the squad's own window,
        there "Select All" and that window's March. True when sent from there; False -> the
        quick popup's March as before (the window is left with its back arrow)."""
        r = self.r
        sx = img.width / 1280
        cap = self._capacity(img, m)
        if cap is None or cap[0] >= cap[1]:
            return False
        r._click(img, (m.cx + GEAR_FROM_MARCH * sx, m.cy), what="zębatka oddziału (pełny skład)")
        time.sleep(1.8)
        big = r.frame()
        if big is None:
            return False
        bm = self._big_march(big)
        if bm is None:
            r.log.append("pełne okno oddziału się nie otworzyło — wysyłam tak, jak jest")
            return False
        # the troops are chosen on the "Soldier" tab -- on "Heroes" the same green button
        # selects / clears the heroes (operator 15.12); never pressed there
        sol = [w for w in r_words(r, big) if _norm(w.text).startswith("soldier") and w.cy > 0.8 * big.height]
        spot = (sol[0].cx, sol[0].cy) if sol else (bm.cx + SOLDIER_FROM_MARCH[0] * sx, bm.cy + SOLDIER_FROM_MARCH[1] * sx)
        r._click(big, spot, what="zakładka Soldier")
        time.sleep(1.0)
        big = r.frame() or big
        if not any(_norm(w.text).startswith("soldier") for w in r_words(r, big)):
            r.log.append("pełne okno oddziału: nie widzę zakładki Soldier — wysyłam tak, jak jest")
            r._click(big, (bm.cx, bm.cy), what="March (pełny oddział)")
            time.sleep(1.5)
            return True
        self._select_all(big, bm)
        time.sleep(0.5)
        big = r.frame() or big
        r._click(big, (bm.cx, bm.cy), what="March (pełny oddział)")
        time.sleep(1.5)
        return True

    def _capacity(self, img, m) -> tuple[int, int] | None:
        """The quick popup's "Troop Capacity 762/2,520" above March (15.12: March (613, 527),
        the number (610, 446))."""
        sx = img.width / 1280
        box = (m.cx - 110 * sx, m.cy - 95 * sx, m.cx + 90 * sx, m.cy - 68 * sx)
        text = " ".join(self._read(img, box))
        got = None
        for a, b in re.findall(r"(\d[\d,.]*)\s*/\s*(\d[\d,.]*)", text):
            a, b = int(re.sub(r"[,.]", "", a)), int(re.sub(r"[,.]", "", b))
            if 0 <= a <= b and b >= 100 and (got is None or a > got[0]):
                got = (a, b)
        return got

    def _big_march(self, img):
        """The squad window's March (bottom right of the panel, 15.12 recording (731, 679)),
        next to the green "Select All" / "Clear"."""
        H, W = img.height, img.width
        words = [w for w in r_words(self.r, img) if _norm(w.text) == "march" and w.cy > 0.85 * H]
        if words:
            return words[0]
        x, y = 0.571 * W, 0.943 * H
        return Word("March", x - 20, y - 7, 40, 14) if green_button(img, x - 139 * W / 1280, y) else None

    def _select_all(self, img, m) -> None:
        """The green "Select All" left of March fills the squad up to its capacity (operator
        15.12: troops out gathering do not die when the main plunders the farm). When full the
        same button reads "Clear" -- never pressed then. 15.12 14:17 Windows OCR did not read
        the white label on green: the graphics card reads it too, and without any label the
        squad's "762 / 2,520" decides (pressed only when less than full, checked after)."""
        r = self.r
        sx = img.width / 1280
        bx, by = m.cx - 139 * sx, m.cy
        box = (bx - 120 * sx, by - 30 * sx, bx + 100 * sx, by + 30 * sx)
        seen = " ".join(_norm(t) for t in self._read(img, box))
        if "clear" in seen:
            return
        if "select" in seen:
            r._click(img, (bx, by), what="Select All (pełny oddział)")
            time.sleep(0.8)
            return
        if not green_button(img, bx, by):
            r.log.append("nie widzę „Select All” — oddział idzie tak, jak jest")
            if r.failure is None:                    # a picture: where the bot looked (15.12 16:09)
                r.failure = (img, [Word(t, bx, by, 1, 1) for t in ("szukane:", "Select All")],
                             f"Select All — szukane przy ({bx:.0f}, {by:.0f}), March ({m.cx:.0f}, {m.cy:.0f})")
            return
        before = self._troops(img, m)
        if before is None or before[0] >= before[1]:
            if before is None:
                r.log.append("„Select All”: nie odczytałam liczby wojsk — nie klikam")
            return
        r._click(img, (bx, by), what="Select All (pełny oddział, po kolorze)")
        time.sleep(0.8)
        img2 = r.frame()
        after = self._troops(img2, m) if img2 is not None else None
        if after is not None and after[0] < before[0]:
            # it was "Clear" after all: the squad emptied -- back to full
            r._click(img2, (bx, by), what="Select All (jeszcze raz)")
            time.sleep(0.8)

    def _read(self, img, box) -> list[str]:
        """Windows OCR and the graphics card on one small box."""
        out = [w.text for w in (self._ocr_box(img, box) or self._ocr_box(img, box, 1))]
        try:
            from farm import gpu_ocr
            crop = img.crop(tuple(int(v) for v in box))
            crop = crop.resize((crop.width * 2, crop.height * 2))
            out += [t for t, _ in gpu_ocr.lines(crop)]
        except Exception:  # noqa: BLE001
            pass
        return out

    def _troops(self, img, m) -> tuple[int, int] | None:
        """The march window's "762 / 2,520" (troops in the squad / its capacity), above the
        hero line: from the recording 15.12 at (628, 340) with March at (731, 679)."""
        sx = img.width / 1280
        box = (m.cx - 200 * sx, m.cy - 355 * sx, m.cx - 10 * sx, m.cy - 323 * sx)
        text = " ".join(self._read(img, box))
        got = None
        for a, b in re.findall(r"(\d[\d,.]*)\s*/\s*(\d[\d,.]*)", text):
            a, b = int(re.sub(r"[,.]", "", a)), int(re.sub(r"[,.]", "", b))
            if 0 <= a <= b and b >= 100 and (got is None or a > got[0]):
                got = (a, b)
        return got

    def _march_word(self, img):
        """The "March" button label of the march window (small white text on blue)."""
        W, H = img.size
        words = self._ocr_box(img, (0.35 * W, 0.55 * H, 0.6 * W, 0.82 * H), 2)
        hit = next((w for w in words if _norm(w.text) == "march"), None)
        return hit or march_button(img)

    def _cancel_march(self, img) -> None:
        """Close the march window / a tile popup without doing anything: tap
        empty ground at the left of the map (away from the coordinate bar)."""
        self.r._click(img, (0.12 * img.width, 0.3 * img.height), what="zamknięcie okna")
        time.sleep(0.6)

    smart = False                       # order the kinds by the stock (the top bar), least first

    def stocks(self, img) -> dict:
        """The top bar: Zent, food, wood, electricity ("951.7M  420.5M  422.5M  671.4M").
        -> {"Mining": n, "Farmland": n, "Lumberyard": n, "Power": n}; {} when unread."""
        # one reader for the panel's diary and the gathering (farm/resources.py: Windows OCR,
        # then the graphics card). 10.12 16:32: "Lumberyard 185.4M" -- food's number on wood:
        # a read that does not agree with the diary of the last 2 h is not trusted.
        try:
            from farm import resources
            got = resources.read_bar(self.r, img)
            hist = resources.history(days=0.1)
        except Exception:  # noqa: BLE001
            return {}
        if not got:
            return {}
        if hist:
            last = hist[-1][1]
            if any(last.get(k) and not (0.5 < got[k] / last[k] < 2.0) for k in resources.KINDS):
                self.r.log.append("zapasy: odczyt paska nie zgadza się z dziennikiem — biorę dziennik")
                got = last
        return {"Mining": got["Zent"], "Farmland": got["Food"], "Lumberyard": got["Wood"], "Power": got["Electricity"]}

    # Operator 15.12: electricity is for research, the main has plenty -- the farm does not
    # gather it; but healing waits below 25M, so then one squad fills it up to 40M by itself
    POWER_LOW, POWER_OK = 25e6, 40e6

    def _power_refill(self, got: dict, kinds: list[str]) -> bool:
        if not got or "Power" in kinds or got.get("Power") is None:
            return False
        p = got["Power"]
        on = p < self.POWER_LOW or (getattr(self.r, "power_refill", False) and p < self.POWER_OK)
        if on != getattr(self.r, "power_refill", False):
            self.r.log.append(f"prąd {fmt_stock(p)}: " + ("poniżej 25M — jeden oddział zbiera prąd do 40M"
                                                          if on else "znowu powyżej 40M — koniec zbierania prądu"))
        self.r.power_refill = on
        return on

    def run(self, kinds: list[str]) -> int:
        """Send the idle squads of self.squads (PEva: 2 and 3, never 1). Returns how many marched."""
        r = self.r
        sent = 0
        try:
            if not self.to_map():
                r.log.append("nie udało się przejść na mapę")
                return 0
            img = r.frame()
            if img is None:
                return 0
            idle = self.idle_squads(img)
            if not idle:
                r.log.append("oddziały " + ", ".join(map(str, self.squads)) + " są w drodze")
                return 0
            got = self.stocks(img) if self.smart else {}
            power = self._power_refill(got, kinds)
            if self.smart and len(set(kinds)) > 1:
                if got:
                    allowed = sorted(set(kinds))
                    kinds = least_first(allowed, got, len(idle))
                    r.log.append("zapasy: " + ", ".join(f"{k} {fmt_stock(got[k])}" for k in sorted(allowed, key=got.get)
                                                         if k in got) + " → " + ", ".join(kinds))
                else:
                    r.log.append("zapasy: nie odczytałam paska u góry — kolejno")
            if power:                       # one squad to the Power Plant, the rest as planned
                kinds = ["Power"] + [k for k in kinds][:max(0, len(idle) - 1)]
            for squad, kind in zip(idle, kinds):
                if self.send(squad, kind):
                    sent += 1
            return sent
        finally:
            r._dismiss_rewards()
            img = r.frame()
            if img is not None and r.scene() != "MAPA" and r.scene() != "CZAT":
                if self._march_word(img) is not None:
                    self._cancel_march(img)        # the march window is still open over the map
                else:
                    x = popup_close(img)           # a tile popup: its X, never a blind tap on the map
                    if x is not None:
                        r._click(img, x, what="zamknięcie okienka")
            r.back_to_chat()
