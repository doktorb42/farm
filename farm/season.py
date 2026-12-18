"""Season 2 (Everfrost Era): read the Season Buildings screen into the base model and
collect the Icebloom (plan S2-1 and S2-2, docs/plan_farmy.md section 14).

From the operator's recording diagnostics/record_20261217_000910 (1280x720):
  the map -> the icon under the resource bar (~160, 38) -> "Season Buildings":
    top right: Frost Core "11.9K/15.0M" (blue crystal), Icebloom "12.5K/15.0M" with
    "1,640/H" under it (white flower), Virus Resistance "60" (yellow sign);
    cards "Lv.N" for Smart Greenhouse I..IV (V is locked: "Season Weekly Pass") and,
    under the "Bio Lab" header, the Bio Lab;
    bottom right: "Collect Resources" with the Icebloom waiting (697) -> "Congratulations!"
    -> a tap on a blank spot; the round back arrow bottom left (25, 680).
Nothing here spends anything: upgrades are farm/season_plan.py + a later step (S2-3).
"""
from __future__ import annotations

import re
import time

from peva.hands.verify import _norm

ICON = (0.125, 0.053)                 # the season icon under the resource bar (map view)
BACK = (0.020, 0.944)
COLLECT = (0.942, 0.848)              # "Collect Resources" (its label; the button around it)
BLANK = (0.501, 0.514)                # closes "Congratulations!" (the operator tapped here)
GREENHOUSES = ("Smart Greenhouse Ⅰ", "Smart Greenhouse Ⅱ", "Smart Greenhouse Ⅲ",
               "Smart Greenhouse Ⅳ", "Smart Greenhouse Ⅴ")
AMOUNT = re.compile(r"(\d[\d.,]*)\s*([KMB]?)\s*/\s*(\d[\d.,]*)\s*([KMB]?)", re.I)
RATE = re.compile(r"(\d[\d.,]*)\s*/\s*h\b", re.I)
LEVEL = re.compile(r"^lv\.?\s*([0-9il|]{1,2})$", re.I)
MIN_COLLECT = 1                       # anything waiting is worth a tap
# -- upgrades (operator recording record_20261217_022224: Greenhouse I 2->3, 3->4, 4->5 short) --
# card -> Tips "Sure to go to tile…" Confirm -> the map centres the building and opens its menu
# -> "Upgrade" icon -> the window "Lv.N -> Lv.N+1", Requirements -> blue Upgrade (never the green
# "Finish Now": diamonds) -> Sophia's free 107-min speedup above the building -> "Level Up!"
# "Tap to close". Short of Frost Core the window shows the amount red and a "Gain" button; its
# Upgrade then opens "Get More" (creeps, and a paid offer) -- closed, nothing bought.
CARDS = {"Smart Greenhouse Ⅰ": (0.414, 0.296), "Smart Greenhouse Ⅱ": (0.497, 0.296),
         "Smart Greenhouse Ⅲ": (0.581, 0.296), "Smart Greenhouse Ⅳ": (0.414, 0.539),
         "Bio Lab": (0.414, 0.840)}
MENU_UPGRADE = (0.566, 0.482)         # the building menu's "Upgrade" icon (718,347 / 737,341)
WIN_UPGRADE = (0.552, 0.728)          # the window's blue Upgrade (706,517 / 706,535)
WIN_CLOSE = (0.601, 0.189)            # its X (769,136)
GETMORE_CLOSE = (0.605, 0.156)        # "Get More" X (774,112)
SOPHIA = (0.498, 0.415)               # the free-speedup bubble over the centred building (638,299)
LEVELUP_CLOSE = (0.500, 0.820)        # "Tap to close" (640,578 / 657,603)
FREE_SPEEDUP_S = 107 * 60             # Sophia: works whenever the time left is <= 107 min (operator)
YIELD_BONUS = 0.12                    # Mastery "Icebloom Production Up" Lv4 (operator 17.12)
TIME = re.compile(r"(\d{1,2}):(\d{2}):(\d{2})")


SPEEDUP_CLOSE = (0.599, 0.164)        # the Speed Up window's X (767,118)
# its numbers (1280x720): the time left on the bar, the helps "2/42" by the handshake
SPEEDUP_LEFT_BOX = (600, 193, 680, 207)
SPEEDUP_HELPS_BOX = (528, 106, 575, 130)


def bright_on_dark(crop, level: int = 170):
    """White digits on a dark bar -> black digits on white (17.12: "01:56:50" read as "01±50")."""
    from PIL import Image, ImageOps
    import numpy as np
    a = np.asarray(crop.convert("L"))
    return ImageOps.expand(Image.fromarray(np.where(a > level, 0, 255).astype("uint8")), 20, 255).convert("RGB")


def read_speedup(r, img) -> dict:
    """{"left_s", "helps", "helps_max"} from the open Speed Up window, each only when read."""
    from PIL import Image
    W, H = img.size
    s = W / 1280
    out: dict = {}

    def reads(box, scale):
        crop = img.crop(tuple(int(v * s) for v in box))
        crop = crop.resize((crop.width * scale, crop.height * scale), Image.LANCZOS)
        texts = []
        for pic in (bright_on_dark(crop), crop):
            try:
                texts.append(" ".join(w.text for w in r.v.ocr_words(pic)))
            except Exception:  # noqa: BLE001
                pass
            try:
                from farm import gpu_ocr
                texts.append(" ".join(t for t, _ in gpu_ocr.lines(pic)))
            except Exception:  # noqa: BLE001
                pass
        return texts

    lefts = []
    for t in reads(SPEEDUP_LEFT_BOX, 5):
        m = TIME.search((t or "").replace(" ", ""))
        if m:
            h, m_, s_ = (int(x) for x in m.groups())
            lefts.append(h * 3600 + m_ * 60 + s_)
    if lefts:
        out["left_s"] = pick(lefts)
    helps = []
    for t in reads(SPEEDUP_HELPS_BOX, 4):
        m = re.search(r"(\d{1,2})\s*/\s*(\d{2})", (t or "").replace(" ", ""))
        if m and int(m.group(1)) <= int(m.group(2)):
            helps.append((int(m.group(1)), int(m.group(2))))
    if helps:
        out["helps"], out["helps_max"] = max(set(helps), key=helps.count)
    return out


SOPHIA_MIN = 0.7


def find_sophia(img):
    """Sophia's bubble (her face in a green ring, a hammer) over a building being upgraded,
    which gives the free 107-min speedup -- (x, y) or None. Operator screenshot 17.12 02:41:
    1.00 on it, <= 0.36 on the map, the menu, the window and Season Buildings."""
    return _bubble(img, "season_sophia.png")


def find_help(img):
    """The alliance-help bubble (a handshake) over a building being upgraded: tapped, the
    allies' helps cut its time (operator 17.12 02:52). 1.00 on it, <= 0.39 elsewhere."""
    # 17.12 16:05 the bubble in the game was ~0.7 of the operator's first (enlarged) crop and
    # was missed at 0.9-1.1: searched from 0.55 to 1.3 (elsewhere <= 0.42 at any of them)
    return _bubble(img, "season_help.png", HELP_SCALES)


HELP_SCALES = tuple(round(0.55 + 0.05 * i, 2) for i in range(16))      # 0.55 .. 1.30


def _bubble(img, name: str, scales=(0.9, 1.0, 1.1)):
    import cv2
    import numpy as np
    from farm.heal import TEMPLATES
    t = cv2.imread(str(TEMPLATES / name))
    if t is None:
        return None
    W, H = img.size
    s = W / 1280
    x0, y0, x1, y1 = int(0.25 * W), int(0.2 * H), int(0.75 * W), int(0.75 * H)
    area = cv2.cvtColor(np.asarray(img.convert("RGB"))[y0:y1, x0:x1], cv2.COLOR_RGB2BGR)
    best = None
    for sc in scales:
        tt = cv2.resize(t, (max(6, int(t.shape[1] * s * sc)), max(6, int(t.shape[0] * s * sc))))
        res = cv2.matchTemplate(area, tt, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(res)
        if best is None or mx > best[0]:
            best = (mx, x0 + loc[0] + tt.shape[1] / 2, y0 + loc[1] + tt.shape[0] / 2)
    return (best[1], best[2]) if best and best[0] >= SOPHIA_MIN else None


def tips_target(words):
    """("greenhouse" | "biolab", level or None) asked by "Sure to go to tile Lv.N …?", from
    the words on the question's own line; None when there is no such line."""
    sure = next((w for w in words if _norm(w.text) == "sure"), None)
    if sure is None:
        return None
    line = " ".join(w.text for w in sorted((w for w in words if abs(w.cy - sure.cy) < max(sure.h, 8)),
                                            key=lambda w: w.x))
    t = _norm(line)
    kind = "greenhouse" if "greenhouse" in t else "biolab" if "biolab" in t else None
    if kind is None:
        return None
    m = re.search(r"lv\.?\s*(\d{1,2})", line, re.I)
    return kind, int(m.group(1)) if m else None


def upgrade_window(words, H: int = 720) -> dict:
    """The upgrade window as read: {"from", "to", "short" (a "Gain" = something missing),
    "time_s" (on the blue button), "finish_now"} -- {} when it is not that window."""
    keys = [_norm(w.text) for w in words]
    if not any(k.startswith("requirement") for k in keys):
        return {}
    out: dict = {"short": any(k == "gain" for k in keys)}
    row = [w for w in words if 0.30 * H <= w.cy <= 0.37 * H]          # the "Lv.2 -> Lv.3" line
    lv = [int(x) for x in re.findall(r"lv\.?\s*(\d{1,2})", " ".join(w.text for w in row), re.I)]
    if len(lv) >= 2:
        out["from"], out["to"] = lv[0], lv[1]
    # "Duration: 00:59:12" (the base, ~496 px) above the Upgrade button's own 00:17:54 (~531 px)
    for w in words:
        m = TIME.search(w.text)
        if not m:
            continue
        h, m_, s_ = (int(x) for x in m.groups())
        key = "duration_s" if w.cy < 0.715 * H else "time_s"
        out[key] = h * 3600 + m_ * 60 + s_
    return out


def number(text: str, unit: str = "") -> float | None:
    """ "11.9" "K" -> 11900; "1,640" -> 1640; "15.0" "M" -> 15e6."""
    t = text.replace(",", ".") if unit else text.replace(",", "")
    try:
        v = float(t)
    except ValueError:
        return None
    return v * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[unit.upper()]


def unique(words) -> list:
    """Windows OCR + the graphics card read the same word twice (17.12 01:28: both amounts
    12,400 and a 5th greenhouse level): each word once, by its text and place."""
    seen, out = set(), []
    for w in words:
        k = (w.text.strip(), round(w.cx / 8), round(w.cy / 8))
        if k not in seen:
            seen.add(k)
            out.append(w)
    return out


def top_bar(words, W: int, H: int) -> dict:
    """{"frost_core", "icebloom", "icebloom_per_h", "resistance"} from the top right corner."""
    sx, sy = W / 1280, H / 720
    top = [w for w in unique(words) if w.cy < 62 * sy and w.cx > 940 * sx]
    out: dict = {}
    amounts = []
    for w in top:
        m = AMOUNT.search(w.text.replace(" ", ""))
        if m and number(m.group(3), m.group(4)) and number(m.group(3), m.group(4)) >= 1e6:
            v = number(m.group(1), m.group(2))
            if v is not None:
                amounts.append((w.cx, v))
    amounts.sort()
    # two engines may read one number at slightly different places: the two columns are
    # ~115 px apart (Frost Core ~1025, Icebloom ~1140) -- one value per column
    cols: dict = {}
    for cx, v in amounts:
        key = "frost_core" if cx < 1085 * sx else "icebloom"
        cols[key] = max(cols.get(key, 0), v)
    if len(cols) == 2:
        out.update(cols)
    rates = [number(m.group(1)) for w in top for m in [RATE.search(w.text.replace(" ", ""))] if m]
    rates = [x for x in rates if x]
    if rates:                                         # a cut read ("655/H" of "4,655/H") is smaller
        out["icebloom_per_h"] = max(rates)
    res = [w for w in top if w.cx > 1225 * sx and re.fullmatch(r"\d{1,5}", w.text.strip())]
    if res:
        out["resistance"] = int(res[0].text.strip())
    return out


# The corner bar read like the main top bar (operator 17.12: "find the object, read the box next
# to it"): each icon found by its picture, the number read alone from a box right of it,
# enlarged. Whole-screen OCR split "5,655/H" into "5," + "655/H" (stored 655/h).
ICONS = {"frost_core": "season_frost_core.png", "icebloom": "season_icebloom.png",
         "resistance": "season_resistance.png"}
ICON_MIN = 0.7
# boxes from the icon's centre, in 1280x720 pixels (Season Buildings, 17.12)
BOXES = {"frost_core": ("frost_core", 18, -16, 102, 2), "icebloom": ("icebloom", 15, -16, 100, 1),
         "icebloom_per_h": ("icebloom", 20, 0, 100, 16), "resistance": ("resistance", 15, -12, 62, 10)}


def find_icons(img) -> dict:
    """{name: (cx, cy)} of the corner bar's icons (top right), each only when sure."""
    import cv2
    import numpy as np
    from farm.heal import TEMPLATES
    W, H = img.size
    s = W / 1280
    x0, y1 = int(0.68 * W), int(0.1 * H)
    area = cv2.cvtColor(np.asarray(img.convert("RGB"))[0:y1, x0:W], cv2.COLOR_RGB2BGR)
    out = {}
    for name, f in ICONS.items():
        t = cv2.imread(str(TEMPLATES / f))
        if t is None:
            continue
        best = None
        for sc in (0.9, 1.0, 1.1):
            tt = cv2.resize(t, (max(6, int(t.shape[1] * s * sc)), max(6, int(t.shape[0] * s * sc))))
            if tt.shape[0] >= area.shape[0] or tt.shape[1] >= area.shape[1]:
                continue
            res = cv2.matchTemplate(area, tt, cv2.TM_CCOEFF_NORMED)
            _, mx, _, loc = cv2.minMaxLoc(res)
            if best is None or mx > best[0]:
                best = (mx, x0 + loc[0] + tt.shape[1] / 2, loc[1] + tt.shape[0] / 2)
        if best is not None and best[0] >= ICON_MIN:
            out[name] = (best[1], best[2])
    return out


def parse_box(key: str, text: str):
    t = (text or "").replace(" ", "")
    if key in ("frost_core", "icebloom"):
        m = AMOUNT.search(t)
        if not m or (number(m.group(3), m.group(4)) or 0) < 1e6:     # "…/15.0M": the storage
            return None
        return number(m.group(1), m.group(2))
    if key == "icebloom_per_h":
        m = RATE.search(t) or re.search(r"(\d[\d.,]*)", t)
        return number(m.group(1)) if m else None
    m = re.search(r"\d{1,5}", t)
    return int(m.group(0)) if m else None


def read_corner(r, img) -> dict:
    """The corner bar by its icons: each value read alone; with two engines the larger
    (a cut read only loses leading digits)."""
    icons = find_icons(img)
    W, H = img.size
    s = W / 1280
    out = {}
    for key, (icon, a, b, c, d) in BOXES.items():
        if icon not in icons:
            continue
        cx, cy = icons[icon]
        crop = img.crop((int(cx + a * s), max(0, int(cy + b * s)), int(min(W, cx + c * s)), int(cy + d * s)))
        crop = crop.resize((crop.width * 4, crop.height * 4))
        vals = []
        for pic in (crop, dark_on_white(crop)):       # as it is, and dark digits on white (the green rate)
            try:
                vals.append(parse_box(key, " ".join(w.text for w in r.v.ocr_words(pic))))
            except Exception:  # noqa: BLE001
                pass
            try:
                from farm import gpu_ocr
                vals.append(parse_box(key, " ".join(t for t, _ in gpu_ocr.lines(pic))))
            except Exception:  # noqa: BLE001
                pass
        v = pick([v for v in vals if v is not None and PLAUSIBLE[key](v)])
        if v is not None:
            out[key] = v
    return out


PLAUSIBLE = {"frost_core": lambda v: 0 <= v <= 15e6, "icebloom": lambda v: 0 <= v <= 15e6,
             "icebloom_per_h": lambda v: 50 <= v <= 1e6, "resistance": lambda v: 0 < v <= 5000}


def pick(vals: list):
    """The value most reads agree on; with no agreement the largest (a cut read only
    loses leading digits: "655" of "5,655")."""
    if not vals:
        return None
    best = max(vals, key=lambda v: (vals.count(v), v))
    return best


def dark_on_white(crop):
    from PIL import Image, ImageOps
    import numpy as np
    a = np.asarray(crop.convert("RGB")).max(axis=2)
    return ImageOps.expand(ImageOps.autocontrast(Image.fromarray(255 - a)), 20, 255).convert("RGB")


def card_levels(words, W: int, H: int) -> dict:
    """{building: level} from the cards: the "Lv.N" over the "Bio Lab" header belong to the
    greenhouses in reading order (I, II, III / IV), the first one under it to the Bio Lab."""
    sy = H / 720
    words = unique(words)
    lv = []
    for w in words:
        m = LEVEL.match(w.text.strip().replace(" ", ""))
        if m:
            n = int(m.group(1).lower().replace("l", "1").replace("i", "1").replace("|", "1"))
            lv.append((w.cy, w.cx, n))
    bio = [w for w in words if _norm(w.text) in ("bio", "biolab")]
    head = min((w.cy for w in bio), default=None)
    out = {}
    if head is None:
        return out
    above = sorted((v for v in lv if v[0] < head), key=lambda v: (round(v[0] / (40 * sy)), v[1]))
    for name, (_, _, n) in zip(GREENHOUSES, above):
        out[name] = n
    below = sorted(v for v in lv if v[0] > head)
    if below:
        out["Bio Lab"] = below[0][2]
    return out


def waiting(words, W: int, H: int) -> int | None:
    """The Icebloom waiting under "Collect Resources" (697), or None if not seen."""
    sx, sy = W / 1280, H / 720
    lab = [w for w in words if _norm(w.text).startswith("collect") and w.cx > 1080 * sx and w.cy > 560 * sy]
    if not lab:
        return None
    y = lab[0].cy
    nums = [w for w in words if re.fullmatch(r"[\d,.]+[KM]?", w.text.strip()) and w.cx > 1100 * sx
            and 5 * sy < w.cy - y < 45 * sy]
    if not nums:
        return 0
    t = nums[0].text.strip()
    return int(number(t[:-1], t[-1]) if t[-1] in "KM" else number(t) or 0)


def fc_income(hist: list) -> float:
    """Frost Core per hour from the readings [t, frost_core, icebloom] of the last 24 h: only
    the rises count (upgrades spend it), 0 with no rise -- it comes from kills alone."""
    rows = [h for h in hist if h and h[1] is not None]
    if len(rows) < 2:
        return 0.0
    span = max(1.0, (rows[-1][0] - rows[0][0]) / 3600)
    if span > 24:
        rows = [h for h in rows if h[0] >= rows[-1][0] - 24 * 3600]
        span = max(1.0, (rows[-1][0] - rows[0][0]) / 3600)
    gain = sum(max(0, b[1] - a[1]) for a, b in zip(rows, rows[1:]))
    return gain / span


class Season:
    def __init__(self, routines, store: dict, upgrades: bool = False) -> None:
        self.r = routines
        self.d = store                        # the bot's state (persists across days)
        self.collected = 0
        self.upgrades = upgrades              # spend Frost Core / Icebloom by the plan (never diamonds)

    def _look(self):
        from peva.hands.routines import r_words
        img = self.r.frame()
        return (img, r_words(self.r, img)) if img is not None else (None, [])

    def open(self) -> tuple:
        from peva.hands.routines import Gatherer
        r = self.r
        if not Gatherer(r).to_map():
            return None, []
        img = r.frame()
        if img is None:
            return None, []
        r._click(img, (ICON[0] * img.width, ICON[1] * img.height), what="sezon: budynki sezonu")
        time.sleep(1.8)
        img, words = self._look()
        seen = _norm(" ".join(w.text for w in words))
        if img is None or not ("greenhouse" in seen or "biolab" in seen or "seasonbuild" in seen):
            r.failure = (img, words, "sezon — okno Season Buildings")
            return None, words
        return img, words

    def upgrade(self, name: str, lv: int) -> str:
        """One upgrade of `name` (now at `lv`) from the open Season Buildings window."""
        r = self.r
        why = self.go_to(name, lv)
        if why:
            return why
        img, words = self._look()
        if img is None:
            return "brak obrazu na mapie"
        W, H = img.size
        up = next((w for w in words if _norm(w.text) == "upgrade" and 0.52 * W < w.cx < 0.62 * W
                   and 0.44 * H < w.cy < 0.56 * H), None)
        r._click(img, (up.cx, up.cy - 0.03 * H) if up else (MENU_UPGRADE[0] * W, MENU_UPGRADE[1] * H),
                 what=f"sezon: {name} — Upgrade")
        time.sleep(1.5)
        img, words = self._look()
        win = upgrade_window(words, H) if img is not None else {}
        if not win:
            r.failure = (img, words, "sezon — okno ulepszenia")
            return "okno ulepszenia się nie otworzyło"
        if win.get("from") not in (None, lv):
            r._click(img, (WIN_CLOSE[0] * W, WIN_CLOSE[1] * H), what="sezon: zamknij (inny poziom)")
            return f"okno pokazuje Lv.{win.get('from')}, a miało być Lv.{lv} — nic nie robię"
        if win["short"]:
            # the game says something is missing: its Upgrade would open "Get More" -- not pressed
            r._click(img, (WIN_CLOSE[0] * W, WIN_CLOSE[1] * H), what="sezon: zamknij (brakuje surowców)")
            return f"{name} Lv.{lv}: gra pokazuje brak surowców („Gain”) — czekam"
        b = next((w for w in words if _norm(w.text) == "upgrade" and w.cx > 0.5 * W and w.cy > 0.66 * H), None)
        if b is not None and b.cx < 0.5 * W:
            b = None                                         # never the green "Finish Now" on the left
        r._click(img, (b.cx, b.cy) if b else (WIN_UPGRADE[0] * W, WIN_UPGRADE[1] * H),
                 what=f"sezon: {name} Lv.{lv}→{lv + 1} — Upgrade (nie Finish Now)")
        time.sleep(2.0)
        img, words = self._look()
        seen = _norm(" ".join(w.text for w in words))
        if "getmore" in seen or "defeatcreeps" in seen:
            r._click(img, (GETMORE_CLOSE[0] * W, GETMORE_CLOSE[1] * H), what="sezon: zamknij Get More (nic nie kupuję)")
            return f"{name}: gra otworzyła „Get More” — zamknięte, nic nie kupione"
        if upgrade_window(words, H):
            r._click(img, (WIN_CLOSE[0] * W, WIN_CLOSE[1] * H), what="sezon: zamknij okno ulepszenia")
            return f"{name}: po Upgrade okno dalej otwarte — ulepszenie nie ruszyło"
        from tech import calc
        ss = self.d.setdefault("season", {})
        if win.get("duration_s") and win.get("time_s"):
            calc.learn(ss, "construction", win["duration_s"], win["time_s"])
        t = win.get("time_s")
        if t is None:                                 # the button unread: the base and the speed (tech/)
            from farm import season_plan as P
            base = win.get("duration_s") or P.lv_row(P.table(), name, lv).get("time_s")
            t = calc.build_time(base, ss) if base else None
        if t is not None and not calc.free_finish(t):
            # e.g. Bio Lab 2->3: 26,104 s base, x0.302 = 2 h 11 min: the free 107 min finishes it
            # once the time left is down to 107 min -- the bot comes back then
            ss["building"] = {"name": name, "lv": lv, "free_at": calc.free_at(t), "end": time.time() + t}
            ss["busy_until"] = ss["building"]["free_at"]
            helped = self.ask_help()
            return (f"{name} Lv.{lv}→{lv + 1}: ruszyło, potrwa {calc.fmt(t)} — darmowe przyspieszenie "
                    f"za {calc.fmt(t - calc.FREE_SPEEDUP_S)} (wtedy wrócę)"
                    + (" | poproszono sojusz o pomoc" if helped else ""))
        spot = find_sophia(img) if img is not None else None
        r._click(img, spot or (SOPHIA[0] * W, SOPHIA[1] * H), what="sezon: darmowe przyspieszenie (Sophia, 107 min)")
        time.sleep(2.0)
        for _ in range(3):
            img, words = self._look()
            seen = _norm(" ".join(w.text for w in words))
            if "levelup" in seen or "taptoclose" in seen:
                r._click(img, (LEVELUP_CLOSE[0] * W, LEVELUP_CLOSE[1] * H), what="sezon: Level Up — zamknij")
                time.sleep(1.0)
                s = self.d.setdefault("season", {}).setdefault("levels", {})
                s[name] = lv + 1
                return f"{name} Lv.{lv}→{lv + 1}: ulepszone (darmowe przyspieszenie)"
            time.sleep(1.0)
        self.d.setdefault("season", {})["busy_until"] = time.time() + 3600
        return f"{name} Lv.{lv}→{lv + 1}: ruszyło, „Level Up” nie widziałam — sprawdzę przy następnym odczycie"

    def ask_help(self) -> bool:
        """The handshake over the building: the alliance's helps shorten a long build.
        It shows a moment after the upgrade starts: up to three looks."""
        spot, img = None, None
        for _ in range(3):
            time.sleep(1.0)
            img = self.r.frame()
            spot = find_help(img) if img is not None else None
            if spot is not None:
                break
        if spot is None:
            if img is not None:
                self.r.failure = self.r.failure or (img, [], "sezon — uścisk dłoni (pomoc)")
            return False
        self.r._click(img, spot, what="sezon: pomoc sojuszu (uścisk dłoni nad budynkiem)")
        time.sleep(1.0)
        self.d.setdefault("season", {}).setdefault("building", {})["help_asked"] = True
        return True

    def go_to(self, name: str, lv: int) -> str | None:
        """Card -> "Sure to go to tile Lv.N <name>?" -> Confirm: the map at the building.
        Returns why not, or None."""
        r = self.r
        img = r.frame()
        if img is None:
            return "brak obrazu"
        W, H = img.size
        cx, cy = CARDS[name]
        r._click(img, (cx * W, cy * H), what=f"sezon: karta {name}")
        time.sleep(1.5)
        img, words = self._look()
        if img is None or "goto" not in _norm(" ".join(w.text for w in words)):
            r.failure = (img, words, "sezon — Tips „Sure to go to tile”")
            return "nie widzę pytania „Sure to go to tile”"
        asked = tips_target(words)
        want = "biolab" if name == "Bio Lab" else "greenhouse"
        if asked is None or asked[0] != want or asked[1] not in (None, lv):
            c = next((w for w in words if _norm(w.text) == "cancel"), None)
            r._click(img, (c.cx, c.cy) if c else (0.566 * W, 0.59 * H), what="sezon: Cancel (nie ten budynek)")
            return f"pytanie o inny budynek niż {name} Lv.{lv} ({asked}) — Cancel"
        c = next((w for w in words if _norm(w.text).strip("-").startswith(("confirm", "cjiif", "conf"))), None)
        r._click(img, (c.cx, c.cy) if c else (0.462 * W, 0.59 * H), what="sezon: Confirm (idź do budynku)")
        time.sleep(2.5)
        return None

    def finish(self) -> str:
        """A building under upgrade, once per visit (operator recording 17.12 02:53): its card ->
        the map with its menu -> "Speed Up" -> the window tells the time left ("01:56:50") and
        the alliance helps ("2/42") -> X (never "Use", never "Finish Now": diamonds). Then the
        handshake (if not asked yet) and, with <= 107 min left, Sophia's bubble -> Level Up."""
        from tech import calc
        r = self.r
        ss = self.d.setdefault("season", {})
        b = ss.get("building") or {}
        name, lv = b.get("name"), int(b.get("lv", 0))
        if name not in CARDS:
            ss.pop("building", None)
            return "budowa: nieznany budynek — zapomniane"
        if int(ss.get("levels", {}).get(name, 0)) > lv:
            # 17.12 03:59: the cards already said Bio Lab 3 (finished by hand) and the bot
            # still went to "Lv.2" -- a card above the stored level = done
            ss.pop("building", None)
            ss.pop("busy_until", None)
            return f"{name} Lv.{lv}→{lv + 1}: już ukończone (karta pokazuje Lv.{ss['levels'][name]})"
        why = self.go_to(name, lv)
        if why:
            return f"{name}: {why}"
        img, words = self._look()
        if img is None:
            return f"{name}: brak obrazu"
        W, H = img.size
        info = self.speedup_window(img, words)
        if info.get("left_s") is not None:
            left = info["left_s"]
            b["free_at"] = time.time() + max(0.0, left - calc.FREE_SPEEDUP_S)
            b["end"] = time.time() + left
            if info.get("helps") is not None:
                b["helps"] = info["helps"]
        img = r.frame() or img
        note = ""
        if not b.get("help_asked") and find_help(img) is not None and self.ask_help():
            note = " | poproszono sojusz o pomoc"
            img = r.frame() or img
        helps = f", pomocy {b['helps']}/{info.get('helps_max', 42)}" if "helps" in b else ""
        if time.time() < float(b.get("free_at", 0)):
            ss["busy_until"] = b["free_at"]
            return (f"{name} Lv.{lv}→{lv + 1}: zostało {calc.fmt(float(b['end']) - time.time())}{helps} — "
                    f"darmowe przyspieszenie za {calc.fmt(float(b['free_at']) - time.time())}{note}")
        spot = find_sophia(img)
        if spot is None:
            ss["busy_until"] = time.time() + 1800
            r.failure = (img, [], "sezon — dymek Sophii")
            return f"{name}: nie widzę dymku Sophii nad budynkiem — spróbuję za 30 min{note}"
        r._click(img, spot, what="sezon: darmowe przyspieszenie (Sophia, 107 min)")
        time.sleep(2.0)
        for _ in range(3):
            img, words = self._look()
            seen = _norm(" ".join(w.text for w in words))
            if "levelup" in seen or "taptoclose" in seen:
                r._click(img, (LEVELUP_CLOSE[0] * W, LEVELUP_CLOSE[1] * H), what="sezon: Level Up — zamknij")
                time.sleep(1.0)
                ss.setdefault("levels", {})[name] = lv + 1
                ss.pop("building", None)
                ss.pop("busy_until", None)
                return f"{name} Lv.{lv}→{lv + 1}: ukończone darmowym przyspieszeniem{note}"
            time.sleep(1.0)
        if time.time() > float(b.get("end", 0)):
            ss.pop("building", None)                  # its time is over anyway: the cards will tell
            ss.pop("busy_until", None)
            return f"{name}: czas budowy minął — poziom sprawdzę na kartach"
        ss["busy_until"] = time.time() + 1800
        return f"{name}: „Level Up” nie widziałam po darmowym przyspieszeniu — spróbuję za 30 min"

    def speedup_window(self, img, words) -> dict:
        """From the building's menu: "Speed Up" -> read -> X. {} when it did not open."""
        r = self.r
        W, H = img.size
        sp = next((w for w in words if _norm(w.text) in ("speed", "speedup") and 0.52 * W < w.cx < 0.64 * W
                   and 0.44 * H < w.cy < 0.56 * H), None)
        r._click(img, (sp.cx, sp.cy - 0.03 * H) if sp else (MENU_UPGRADE[0] * W, MENU_UPGRADE[1] * H),
                 what="sezon: menu budynku — Speed Up (tylko odczyt)")
        time.sleep(1.5)
        img2, words2 = self._look()
        if img2 is None:
            return {}
        seen = _norm(" ".join(w.text for w in words2))
        if not ("selectspeedup" in seen or "sophia" in seen or "freespeedup" in seen):
            return {}
        info = read_speedup(r, img2)
        r._click(img2, (SPEEDUP_CLOSE[0] * W, SPEEDUP_CLOSE[1] * H), what="sezon: zamknij Speed Up (nic nie używam)")
        time.sleep(1.0)
        return info

    def plan(self) -> tuple[str, str] | None:
        from farm import season_plan as P
        s = self.d.get("season", {})
        if time.time() < float(s.get("busy_until", 0)):
            return None                                   # one building is still being built
        if "frost_core" not in s or "icebloom" not in s or len(s.get("levels", {})) < 5:
            return None
        b = P.Base(frost_core=s["frost_core"], icebloom=s["icebloom"], levels=dict(s["levels"]),
                   yield_bonus=YIELD_BONUS)
        return P.next_step(b, fc_income(self.d.get("season_hist", [])))

    def run(self) -> str:
        r = self.r
        try:
            img, words = self.open()
            if img is None:
                return "sezon: nie otworzyłam Season Buildings"
            bar = top_bar(words, img.width, img.height)
            try:
                bar.update(read_corner(r, img))       # by the icons -- wins over the whole-screen read
            except Exception:  # noqa: BLE001
                pass
            levels = card_levels(words, img.width, img.height)
            s = self.d.setdefault("season", {})
            s.update(bar)
            if len(levels) >= 4:                      # a full read replaces (17.12: a stray "GH Ⅴ 4" stayed)
                s["levels"] = levels
            else:
                s.setdefault("levels", {}).update(levels)
            s["at"] = time.time()
            hist = self.d.setdefault("season_hist", [])
            if "frost_core" in bar:
                hist.append([round(time.time()), bar["frost_core"], bar.get("icebloom")])
                del hist[:-60]
            left = waiting(words, img.width, img.height)
            if left and left >= MIN_COLLECT:
                r._click(img, (COLLECT[0] * img.width, COLLECT[1] * img.height + 0.01 * img.height),
                         what="sezon: Collect Resources")
                time.sleep(1.5)
                img2, words2 = self._look()
                seen = _norm(" ".join(w.text for w in words2))
                if "overflow" in seen or "collectanyway" in seen:      # storage full: never waste
                    cancel = next((w for w in words2 if _norm(w.text) == "cancel"), None)
                    if cancel:
                        r._click(img2, (cancel.cx, cancel.cy), what="sezon: Cancel (magazyn pełny)")
                    left = 0
                else:
                    self.collected = left
                    r._click(img2 or img, (BLANK[0] * img.width, BLANK[1] * img.height), what="sezon: zamknij nagrodę")
                    time.sleep(1.0)
            parts = []
            if "frost_core" in bar:
                parts.append(f"Frost Core {bar['frost_core']:,.0f}, Icebloom {bar['icebloom']:,.0f}")
            if "icebloom_per_h" in bar:
                parts.append(f"{bar['icebloom_per_h']:,.0f}/h")
            if "resistance" in bar:
                parts.append(f"odporność {bar['resistance']}")
            if levels:
                parts.append("poziomy " + ", ".join(f"{k.replace('Smart Greenhouse ', 'GH ')} {v}"
                                                   for k, v in levels.items()))
            parts.append(f"odebrane Icebloom {self.collected}" if self.collected else "nic do odebrania")
            b = self.d.get("season", {}).get("building")
            if self.upgrades and b:
                parts.append("budowa: " + self.finish())
            elif self.upgrades:
                step = None
                try:
                    step = self.plan()
                except Exception:  # noqa: BLE001
                    step = None
                if step is None:
                    parts.append("ulepszenie: czekam (plan: Bio Lab najpierw)")
                else:
                    name, why = step
                    lv = int(self.d["season"]["levels"].get(name, 0))
                    parts.append(f"ulepszenie: {why} → " + self.upgrade(name, lv))
            return "sezon: " + " | ".join(parts)
        finally:
            from peva.hands.recover import season_screen
            img, words = self._look()
            if img is not None and season_screen(words):    # after an upgrade it is the map: no "back" there (Hero)
                r._click(img, (BACK[0] * img.width, BACK[1] * img.height), what="sezon: wstecz")
                time.sleep(1.0)
            r.to_base()
