"""Map scanner: find a player's base on the far world map (the "houses" view).

How (operator 03.12): zoom out until the map shows only grey houses with their
level under each; open the houses of the wanted level one by one (the popup
gives nick, X:Y, power, kills, alliance); walk the map outwards ring by ring
until no bases are seen; remember everything in a file, so the same places are
not searched twice.

Safety: the only things clicked are a house (opens its info popup) and empty
grass (closes it). Scout / Attack / Team Up around the opened house are never
clicked; grass spots are chosen away from them and checked to be plain grass.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from peva.hands.verify import Word, _norm

TEMPLATES = Path(__file__).with_name("templates")
HOUSE_MIN = 0.72               # template score of a house (the screenshot of 03.12: 0.84-1.0)
CENTER = (0.5, 0.55)           # an opened house is moved here (popup above it)
STEP = 0.55                    # one walk step: this part of the screen
DEDUP = 1.2                    # game units: the same base (neighbours can be only 2 apart: 982:350 / 984:351)
NO_GO = [                      # UI on the far map (fractions): legend, minimap, Alliance TP, HQ, edges
    (0.0, 0.0, 0.12, 0.30), (0.91, 0.0, 1.0, 0.20), (0.0, 0.86, 0.08, 1.0), (0.92, 0.86, 1.0, 1.0),
]


def _in_no_go(x: float, y: float, W: int, H: int) -> bool:
    fx, fy = x / W, y / H
    if fx < 0.03 or fx > 0.97 or fy < 0.06 or fy > 0.95:
        return True
    return any(a <= fx <= c and b <= fy <= d for a, b, c, d in NO_GO)


def house_spots(img) -> list[tuple[float, float, float]]:
    """Grey houses (player bases) on the far map: (x, y, score), house centre in picture px."""
    import cv2
    import numpy as np
    tpl = cv2.imread(str(TEMPLATES / "map_house.png"), cv2.IMREAD_GRAYSCALE)
    if tpl is None:
        return []
    W, H = img.size
    s = W / 1280
    if abs(s - 1) > 0.02:
        tpl = cv2.resize(tpl, (max(8, int(tpl.shape[1] * s)), max(8, int(tpl.shape[0] * s))))
    g = cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2GRAY)
    res = cv2.matchTemplate(g, tpl, cv2.TM_CCOEFF_NORMED)
    ys, xs = np.where(res >= HOUSE_MIN)
    th, tw = tpl.shape
    out: list[tuple[float, float, float]] = []
    for y, x in sorted(zip(ys, xs), key=lambda p: -res[p[0], p[1]]):
        cx, cy = x + tw / 2, y + th / 2
        if all(abs(cx - a) > 15 * s or abs(cy - b) > 15 * s for a, b, _ in out):
            out.append((float(cx), float(cy), float(res[y, x])))
    return [p for p in out if not _in_no_go(p[0], p[1], W, H)]


POPUP_ZONE = (0.36, 0.12, 0.64, 0.72)   # an opened base: its popup above, Scout/Attack/Team Up around it


def in_popup_zone(x: float, y: float, W: int, H: int) -> bool:
    a, b, c, d = POPUP_ZONE
    return a * W <= x <= c * W and b * H <= y <= d * H


def legend_seen(img) -> bool:
    """The far map's legend top-left (Resources / Creep / Food / Electricity / Zent / Wood)."""
    import cv2
    import numpy as np
    tpl = cv2.imread(str(TEMPLATES / "map_legend.png"), cv2.IMREAD_GRAYSCALE)
    if tpl is None:
        return False
    W, H = img.size
    g = cv2.cvtColor(np.asarray(img.convert("RGB").crop((0, 0, int(0.2 * W), int(0.38 * H)))), cv2.COLOR_RGB2GRAY)
    s = W / 1280
    for k in (0.85, 0.92, 1.0, 1.08):
        t = cv2.resize(tpl, (max(8, int(tpl.shape[1] * s * k)), max(8, int(tpl.shape[0] * s * k))))
        if t.shape[0] >= g.shape[0] or t.shape[1] >= g.shape[1]:
            continue
        if cv2.minMaxLoc(cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED))[1] >= 0.55:
            return True
    return False


def pill_sheet(img, spots, scale: int = 4, per_row: int = 6):
    """The level pills of all houses, enlarged and made black-on-white, side by side on
    one white sheet: one OCR read of real-looking text instead of tiny 5-px digits.
    Returns (sheet, cells) with cells[i] = the sheet box of spot i."""
    import numpy as np
    from PIL import Image as _I
    W, _H = img.size
    s = W / 1280
    cw, ch = int(26 * s), int(11 * s)          # the inside of the pill only (no house, no frame)
    pad = 24
    cell_w, cell_h = cw * scale + 2 * pad, ch * scale + 2 * pad
    rows = (len(spots) + per_row - 1) // per_row
    sheet = _I.new("L", (max(1, per_row * cell_w), max(1, rows * cell_h)), 255)
    cells = []
    g = img.convert("L")
    for i, (x, y, *_r) in enumerate(spots):
        # find the pill: the light band under the house
        col = np.asarray(g.crop((int(x - 10 * s), int(y + 6 * s), int(x + 10 * s), int(y + 44 * s)))).astype(int)
        light = col.mean(axis=1) > np.percentile(col, 85) - 25
        best, run, start = (0, 0), 0, 0
        for k, v in enumerate(list(light) + [False]):
            if v:
                run, start = run + 1, (start if run else k)
            else:
                if run > best[1]:
                    best = (start, run)
                run = 0
        mid = y + 6 * s + (best[0] + best[1] / 2 if best[1] else 14 * s)
        box = (int(x - cw / 2), int(mid - ch / 2), int(x + cw / 2), int(mid + ch / 2) + 1)
        crop = g.crop(box).resize((cw * scale, ch * scale), _I.Resampling.BICUBIC)
        a = np.asarray(crop).astype(int)
        bg = np.percentile(a, 80)                  # the pill's light background
        ink = (a < bg - 55).astype("uint8")
        # grass in the rounded corners touches the border: not ink
        import cv2
        n, lab, stats, _c = cv2.connectedComponentsWithStats(ink, 8)
        for j in range(1, n):
            x0, y0, w0, h0 = stats[j, :4]
            if x0 == 0 or y0 == 0 or x0 + w0 >= ink.shape[1] or y0 + h0 >= ink.shape[0]:
                ink[lab == j] = 0
        crop = _I.fromarray(np.where(ink > 0, 0, 255).astype("uint8"))
        cx, cy = (i % per_row) * cell_w, (i // per_row) * cell_h
        sheet.paste(crop, (cx + pad, cy + pad))
        cells.append((cx, cy, cx + cell_w, cy + cell_h))
    return sheet.convert("RGB"), cells


LOOKALIKE = {"1": "17", "7": "71", "3": "38", "8": "830", "5": "56", "6": "65", "0": "08"}


def maybe_level(lv: int | None, level: int) -> bool:
    """Could the read level be the wanted one? Tiny digits: 27 may be read as 21."""
    if not level or lv is None or lv == level:
        return True
    a, b = str(lv), str(level)
    return len(a) == len(b) and all(x == y or y in LOOKALIKE.get(x, x) for x, y in zip(a, b))


def parse_level(words) -> int | None:
    t = "".join(w.text for w in words)
    t = t.replace("O", "0").replace("o", "0").replace("l", "1").replace("I", "1").replace("S", "5")
    m = re.search(r"\d{1,2}", t)
    return int(m.group()) if m else None


def parse_popup(words, H: int = 720) -> dict | None:
    """The base popup: header nick, "(X:982 Y:350)", Power, Kills, Alliance."""
    power = next((w for w in words if _norm(w.text).startswith("power")), None)
    if power is None:
        return None
    text = " ".join(w.text for w in words)
    m = re.search(r"X\s*[:;.]?\s*(\d{1,4})\D{0,4}Y\s*[:;.]?\s*(\d{1,4})", text)
    if not m:
        return None
    cw = next((w for w in words if re.search(r"X\s*[:;.]?\s*\d", w.text)), None)
    cy = cw.cy if cw is not None else power.cy - 0.04 * H
    # the nick: the header line, ~0.08 H above the coordinates, in the popup's columns
    head = sorted((w for w in words if cy - 0.12 * H < w.cy < cy - 0.035 * H
                   and power.x - 0.03 * H < w.x < power.x + 0.35 * H), key=lambda w: w.x)
    while head and len(head[0].text) == 1 and head[0].text in "Oo0iI①ⓘ@©":
        head = head[1:]                  # the round (i) icon left of the nick
    nick = " ".join(w.text for w in head).strip()

    def value(label: str) -> str:
        lab = next((w for w in words if _norm(w.text).startswith(label)), None)
        if lab is None:
            return ""
        row = sorted((w for w in words if abs(w.cy - lab.cy) < 0.6 * max(lab.h, 8) and w.x > lab.x + lab.w),
                     key=lambda w: w.x)
        return " ".join(w.text for w in row).strip()
    return {"nick": nick, "x": int(m.group(1)), "y": int(m.group(2)), "power": value("power"),
            "kills": value("kills"), "alliance": value("alliance").strip("-").strip()}


def nick_matches(nick: str, query: str) -> bool:
    """Starts with the query, ignoring case, spaces and the [TAG]."""
    n = re.sub(r"^\s*\[[^\]]*\]", "", nick or "")
    k = lambda s: re.sub(r"[^0-9a-z]", "", s.lower().replace("ł", "l"))
    return bool(k(query)) and (k(n).startswith(k(query)) or k(nick).startswith(k(query)))


def spiral():
    """Moves of an outward spiral (in screens): R, D, L L, U U, R R R, ...
    Yields (dx, dy, ring_end): ring_end marks the last screen of a ring."""
    dirs = [(1, 0), (0, 1), (-1, 0), (0, -1)]
    n, d = 1, 0
    while True:
        for _ in range(2):
            for i in range(n):
                dx, dy = dirs[d]
                yield dx, dy, (d == 3 and i == n - 1)
            d = (d + 1) % 4
        n += 1


def _same_view(a, b) -> bool:
    import numpy as np
    x = np.asarray(a.convert("L").resize((64, 36))).astype(int)
    y = np.asarray(b.convert("L").resize((64, 36))).astype(int)
    return float(abs(x - y).mean()) < 3.0


class Atlas:
    """The file of seen bases of one state: atlas/state_<n>.json (local only)."""

    def __init__(self, root: Path, state: str) -> None:
        self.path = Path(root) / "atlas" / f"state_{state or 'unknown'}.json"
        try:
            self.d = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.d = {}
        self.d.setdefault("players", {})

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.d, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def add(self, rec: dict) -> None:
        rec = dict(rec, at=time.strftime("%Y-%m-%d %H:%M"))
        for k, v in list(self.d["players"].items()):
            if abs(v["x"] - rec["x"]) <= 1 and abs(v["y"] - rec["y"]) <= 1:
                del self.d["players"][k]
        self.d["players"][f"{rec['x']},{rec['y']}"] = rec
        self.save()

    def near(self, x: float, y: float) -> dict | None:
        for v in self.d["players"].values():
            if abs(v["x"] - x) <= DEDUP and abs(v["y"] - y) <= DEDUP:
                return v
        return None

    def find(self, query: str, level: int = 0) -> list[dict]:
        return [v for v in self.d["players"].values() if nick_matches(v.get("nick", ""), query)
                and (not level or v.get("level") in (None, level))]


class MapScanner:
    def __init__(self, routines, root: Path) -> None:
        self.r = routines
        self.root = Path(root)
        self.atlas: Atlas | None = None
        self.m = None              # 2x2: game units per screen px (far map), learned from popups
        self.ref = None            # (screen x, screen y, game x, game y) of a known base in the current view
        self.pairs: list = []      # (screen dx, dy, game dx, dy) samples for self.m
        self.stopped = False
        self.opened = 0
        self.edges = 0

    # -- reading ------------------------------------------------------------
    def _ocr(self, img, box, scale: int = 2):
        x0, y0, x1, y1 = (int(v) for v in box)
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(img.width, x1), min(img.height, y1)
        if x1 - x0 < 4 or y1 - y0 < 4:
            return []
        crop = img.crop((x0, y0, x1, y1)).resize(((x1 - x0) * scale, (y1 - y0) * scale))
        words = self.r.v.ocr_words(crop)
        return [Word(w.text, x0 + w.x / scale, y0 + w.y / scale, w.w / scale, w.h / scale) for w in words]

    def levels(self, img, spots) -> dict:
        """Levels of all houses at once (03.12: tiny crops per house read nothing):
        the whole screen x2, the number whose centre is in the pill under a house."""
        W, H = img.size
        s = W / 1280
        out: dict = {}
        if spots:
            sheet, cells = pill_sheet(img, spots)
            words = [w for w in self.r.v.ocr_words(sheet) if re.fullmatch(r"[0-9OolISZ]{1,2}", w.text.strip())]
            for (x, y, *_r), (a, b, c, d) in zip(spots, cells):
                inside = [w for w in words if a <= w.cx <= c and b <= w.cy <= d]
                lv = parse_level(inside[:1]) if len(inside) == 1 else None
                if lv is not None and 1 <= lv <= 40:
                    out[(x, y)] = lv
            if len(out) >= 0.8 * len(spots):
                return out
        for sc in (2, 3):
            words = [w for w in self._ocr(img, (0, 0.04 * H, W, 0.97 * H), sc)
                     if re.fullmatch(r"[0-9OolISZ]{1,2}", w.text.strip())]
            for x, y, _ in spots:
                if (x, y) in out:
                    continue
                cand = [w for w in words if abs(w.cx - x) < 18 * s and 8 * s < w.cy - y < 36 * s]
                if cand:
                    lv = parse_level([min(cand, key=lambda w: abs(w.cx - x))])
                    if lv is not None and 1 <= lv <= 40:
                        out[(x, y)] = lv
            if len(out) >= 0.8 * len(spots):
                break
        return out

    def level_of(self, img, x: float, y: float) -> int | None:
        s = img.width / 1280
        box = (x - 45 * s, y + 6 * s, x + 45 * s, y + 40 * s)      # the pill under the house, with room
        for sc in (3, 2):
            lv = parse_level(self._ocr(img, box, sc))
            if lv is not None and 1 <= lv <= 40:
                return lv
        return None

    def far_view(self, img) -> tuple[bool, str]:
        """The far map shows the legend top-left: "State 772", Resources, Creep, Food..."""
        W, H = img.size
        words = self._ocr(img, (0, 0, 0.14 * W, 0.32 * H), 2)
        keys = {_norm(w.text) for w in words}
        m = re.search(r"State\s*(\d{3,4})", " ".join(w.text for w in words), re.I)
        state = m.group(1) if m else ""
        ok = legend_seen(img) or bool(keys & {"resources", "creep", "electricity"}) or bool(state)
        return ok, state

    # -- moving -------------------------------------------------------------
    def to_far_view(self) -> str | None:
        from peva.hands.routines import Gatherer
        r = self.r
        img = r.frame()
        if img is None:
            return None
        ok, state = self.far_view(img)
        if ok:                         # already zoomed out (the eyes call this view "unknown")
            return state or "772"
        if r.scene() != "MAPA" and not self._near_map(img):
            if not Gatherer(r).to_map():
                r.log.append("mapa: nie udało się przejść na mapę")
                return None
        for _ in range(7):
            img = r.frame()
            if img is None:
                return None
            ok, state = self.far_view(img)
            if ok:
                return state or "772"
            if not r.v.wheel_at(img, (img.width / 2, img.height / 2), -8):
                self.stopped = True
                r.log.append("mapa: przerwane (ruszyłeś myszą)")
                return None
            time.sleep(1.2)
        r.log.append("mapa: nie widzę dalekiego widoku (legendy „State …”)")
        return None

    def ensure_far(self) -> bool:
        """A tap on the far map zooms in (03.12): back out to the houses. The reference
        base stays near the middle (the wheel zooms around it)."""
        r = self.r
        img = r.frame()
        if img is None:
            return False
        if self.far_view(img)[0]:
            return True
        last = self.ref
        for _ in range(6):
            if not r.v.wheel_at(img, (img.width / 2, img.height / 2), -8):
                self.stopped = True
                r.log.append("mapa: przerwane (ruszyłeś myszą)")
                return False
            time.sleep(1.2)
            img = r.frame()
            if img is None:
                return False
            if self.far_view(img)[0]:
                self.ref = None
                if last is not None:
                    W, H = img.size
                    spots = house_spots(img)
                    if spots:
                        near = min(spots, key=lambda p: abs(p[0] - W / 2) + abs(p[1] - H / 2))
                        if abs(near[0] - W / 2) < 0.08 * W and abs(near[1] - H / 2) < 0.12 * H:
                            self.ref = (near[0], near[1], last[2], last[3])
                return True
        r.log.append("mapa: nie wróciłam do dalekiego widoku")
        return False

    def _near_map(self, img) -> bool:
        """Half zoomed out map (between the near view and the houses): houses or the
        right-side map buttons are there. Then no trip to the base is needed."""
        if house_spots(img):
            return True
        W, H = img.size
        words = self._ocr(img, (0.88 * W, 0.55 * H, W, H), 2)
        return any(_norm(w.text).startswith(("headquarters", "warehouse")) for w in words)

    def grass_spot(self, img, avoid=None):
        """Plain grass to tap (closes the popup): far from the opened house and its buttons."""
        import numpy as np
        W, H = img.size
        a = np.asarray(img.convert("RGB")).astype(int)
        for fx, fy in ((0.5, 0.9), (0.25, 0.86), (0.75, 0.86), (0.2, 0.5), (0.8, 0.5), (0.3, 0.12), (0.7, 0.12)):
            x, y = int(fx * W), int(fy * H)
            if _in_no_go(x, y, W, H):
                continue
            if avoid is not None and abs(x - avoid[0]) < 0.2 * W and abs(y - avoid[1]) < 0.3 * H:
                continue
            p = a[max(0, y - 22):y + 22, max(0, x - 22):x + 22]
            if p.size and p.std(axis=(0, 1)).max() < 22 and (p.max(axis=2) - p.min(axis=2)).mean() > 25:
                return x, y           # even, coloured (not grey/white): grass, no icon
        return None

    def close_popup(self) -> bool:
        r = self.r
        for _ in range(3):
            img = r.frame()
            if img is None:
                return False
            W, H = img.size
            words = self._ocr(img, (0.25 * W, 0.05 * H, 0.75 * W, 0.6 * H), 1)
            if not any(_norm(w.text).startswith(("power", "kills", "teleport", "occupy")) for w in words):
                return True
            spot = self.grass_spot(img, (CENTER[0] * W, CENTER[1] * H))
            if spot is None:
                r.log.append("mapa: nie widzę wolnej trawy, żeby zamknąć okienko")
                return False
            if not r._click(img, spot, what="trawa (zamknięcie okienka)"):
                self.stopped = True
                return False
            time.sleep(0.9)
        return False

    def open_house(self, img, x: float, y: float) -> dict | None:
        r = self.r
        if not r._click(img, (x, y), what="baza na mapie"):
            self.stopped = True
            return None
        self.opened += 1
        time.sleep(1.0)
        rec = None
        for _ in range(2):
            img2 = r.frame()
            if img2 is None:
                break
            W, H = img2.size
            for sc in (2, 1):
                rec = parse_popup(self._ocr(img2, (0.33 * W, 0.1 * H, 0.67 * W, 0.5 * H), sc), H)
                if rec:
                    break
            if rec:
                break
            time.sleep(0.8)
        return rec

    # -- coordinates --------------------------------------------------------
    def _learn(self, sx, sy, gx, gy) -> None:
        if self.ref is not None:
            dsx, dsy = sx - self.ref[0], sy - self.ref[1]
            if abs(dsx) + abs(dsy) > 40:
                self.pairs.append((dsx, dsy, gx - self.ref[2], gy - self.ref[3]))
        if len(self.pairs) >= 2:
            import numpy as np
            A = np.array([[p[0], p[1]] for p in self.pairs], float)
            B = np.array([[p[2], p[3]] for p in self.pairs], float)
            sol, *_ = np.linalg.lstsq(A, B, rcond=None)
            if np.linalg.matrix_rank(A) == 2:
                self.m = sol.T.tolist()                  # game = m @ screen
                if self.atlas is not None:
                    self.atlas.d["m"] = self.m
                    self.atlas.save()

    def game_at(self, sx: float, sy: float):
        if self.m is None or self.ref is None:
            return None
        dx, dy = sx - self.ref[0], sy - self.ref[1]
        return (self.ref[2] + self.m[0][0] * dx + self.m[0][1] * dy,
                self.ref[3] + self.m[1][0] * dx + self.m[1][1] * dy)

    # -- one screen -----------------------------------------------------------
    def scan_screen(self, query: str, level: int) -> dict | None:
        """Open every not-yet-known house of the wanted level on this screen.
        Returns the found player's record, or None."""
        r = self.r
        skipped: set = set()
        self.popup_open = self._popup_open()
        for _ in range(40):
            if self.stopped or not self.ensure_far():
                return None
            img = r.frame()
            if img is None:
                return None
            W, H = img.size
            todo = []
            spots = house_spots(img)
            lvs = self.levels(img, spots) if level else {}
            for x, y, _s in spots:
                if self.popup_open and in_popup_zone(x, y, W, H):
                    continue                      # under the popup / next to Scout, Attack, Team Up
                g = self.game_at(x, y)
                known = self.atlas.near(*g) if g is not None else None
                if known is not None:
                    if query and nick_matches(known.get("nick", ""), query) and \
                            (not level or known.get("level") in (None, level)):
                        return known
                    continue
                if any(abs(x - a) < 12 and abs(y - b) < 12 for a, b in skipped):
                    continue
                lv = lvs.get((x, y))
                if level and lv is None:
                    lv = self.level_of(img, x, y)
                if level and not maybe_level(lv, level):
                    skipped.add((x, y))           # another level: not opened (and not stored)
                    continue
                todo.append((abs(x - W / 2) + abs(y - H / 2), x, y, lv))
            if not todo:
                return None
            _, x, y, lv = min(todo)
            rec = self.open_house(img, x, y)
            self.popup_open = True                # (or a tile menu): its zone is avoided from now on
            if rec is None:
                skipped.add((x, y))
                continue
            rec["level"] = lv
            # the opened house is moved to the centre: there it is the new reference
            if self.ref is not None:
                self._learn(x, y, rec["x"], rec["y"])
            self.ref = None
            img2 = r.frame()
            if img2 is not None:
                near = min(house_spots(img2) or [(CENTER[0] * W, CENTER[1] * H, 0)],
                           key=lambda p: abs(p[0] - CENTER[0] * W) + abs(p[1] - CENTER[1] * H))
                self.ref = (near[0], near[1], rec["x"], rec["y"])
            self.atlas.add(rec)
            r.log.append(f"mapa: {rec['nick'] or '?'} lv{lv if lv else '?'} X:{rec['x']} Y:{rec['y']}")
            # everything moved with the opened house: shift what was looked at, add the house itself
            sx, sy = (self.ref[0] - x, self.ref[1] - y) if self.ref else (CENTER[0] * W - x, CENTER[1] * H - y)
            skipped = {(a + sx, b + sy) for a, b in skipped}
            skipped.add((x + sx, y + sy))
            if query and nick_matches(rec["nick"], query) and (not level or lv in (None, level)):
                return rec                        # its popup stays open for the operator
            # no tap on the grass to close it (on the far map that zooms in, 03.12):
            # the next house is opened straight away
        return None

    def _popup_open(self) -> bool:
        img = self.r.frame()
        if img is None:
            return False
        W, H = img.size
        words = self._ocr(img, (0.3 * W, 0.08 * H, 0.7 * W, 0.75 * H), 1)
        return any(_norm(w.text).startswith(("power", "kills", "scout", "attack", "teleport", "march"))
                   for w in words)

    # -- the walk -------------------------------------------------------------
    def _move(self, dx_frac: float, dy_frac: float) -> bool:
        """Show the part of the map `dx_frac` screens right / `dy_frac` down (drag the other way)."""
        r = self.r
        img = r.frame()
        if img is None:
            return False
        W, H = img.size
        for _ in range(3):
            spot = self.grass_spot(img)
            if spot is not None:
                break
            time.sleep(0.5)
            img = r.frame() or img
        a = spot or (0.5 * W, 0.5 * H)
        b = (a[0] - dx_frac * W, a[1] - dy_frac * H)
        b = (min(max(b[0], 0.04 * W), 0.96 * W), min(max(b[1], 0.08 * H), 0.94 * H))
        before = img
        if not r.v.drag(img, a, b, steps=20, hold=0.4):
            self.stopped = True
            r.log.append("mapa: przerwane (ruszyłeś myszą)")
            return False
        after = r.frame()
        if after is not None and _same_view(before, after):
            self.edges += 1
            r.log.append("mapa: krawędź — mapa się nie przesuwa")
            time.sleep(0.5)
            return self.ensure_far()
        if self.ref is not None:
            self.ref = (self.ref[0] + b[0] - a[0], self.ref[1] + b[1] - a[1], self.ref[2], self.ref[3])
        time.sleep(1.0)
        return self.ensure_far()

    def run(self, query: str = "", level: int = 0, max_screens: int = 80, max_min: float = 40) -> dict | None:
        """Search (query given) or scan (query empty) outwards from the current place,
        ring by ring; a scan ends after a whole ring without any base."""
        r = self.r
        state = self.to_far_view()
        if state is None:
            return None
        self.atlas = Atlas(self.root, state)
        self.m = self.atlas.d.get("m")
        try:                                    # one real far-map frame (local only): for tuning
            img = r.frame()
            if img is not None:
                d = self.root / "diagnostics"
                d.mkdir(exist_ok=True)
                img.save(d / f"map_sample_{time.strftime('%Y%m%d_%H%M%S')}.png")
        except OSError:
            pass
        if query:
            hits = self.atlas.find(query, level)
            if hits:
                r.log.append("mapa: z zapisu (" + hits[0].get("at", "?") + ")")
                return dict(hits[0], from_file=True)
        end = time.monotonic() + 60 * max_min
        screens = 0
        ring_bases = 0
        for k, (dx, dy, ring_end) in enumerate(spiral()):
            if screens >= max_screens or time.monotonic() > end or self.stopped:
                break
            img = r.frame()
            if img is not None:
                ring_bases += len(house_spots(img))
            found = self.scan_screen(query, level)
            if found:
                return found
            screens += 1
            if ring_end:
                if not query and ring_bases == 0 and k > 0:
                    r.log.append("mapa: cały pierścień bez baz — koniec")
                    break
                ring_bases = 0
            if not self._move(dx * STEP, dy * STEP * 1.25):
                break
        r.log.append(f"mapa: obejrzane ekrany {screens}, otwarte bazy {self.opened}, "
                     f"w zapisie {len(self.atlas.d['players'])}")
        return None
