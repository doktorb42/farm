"""8h Peace Shield when someone attacks PEva's base (from the operator's
recording diagnostics/record_20261125_013610, made during a real attack).

  sign:     the whole screen pulses red while a march is coming at the base
            (edges red-tinted; normal screens have none). Seen in several
            frames over ~15 s before anything is done.
  check:    map -> the red alert icon left (next to the magnifier) ->
            "Personal Intel": "Attack from ..." = an attack. Only "Scout"
            and no "Attack" = a scout -> nothing is used.
  shield:   Warehouse (right column) -> Items -> the 8h shield -> its popup
            must read "Peace Shield" + "8 hours" -> "Use".

"Use" is pressed here and nowhere else in PEva, and only under a popup that
was read as the 8h Peace Shield (never the 24h one, never diamonds).
"""
from __future__ import annotations

import re
import time

from peva.hands.verify import _norm


def bar_fraction(a, min_green: int) -> float | None:
    """One bar's pixels (rows x columns x RGB): green = left, dark grey = used. The white
    timer digits sit on the bar: gaps up to ~60 px inside it are skipped (12.12 07:00: the
    digits ended the bar early -- 02:32 left was read as "8 h 0 min")."""
    import numpy as np
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    green = ((g > 150) & (r < 170) & (b < 120)).mean(axis=0) > 0.5
    dark = ((abs(r - g) < 12) & (abs(g - b) < 12) & (r > 40) & (r < 90)).mean(axis=0) > 0.5
    gi = np.where(green)[0]
    if len(gi) < min_green:
        return None
    start = gi.min()
    bar = np.where(green | dark)[0]
    bar = bar[bar >= start]
    end = start
    for x in bar:
        if x - end > 60 * a.shape[1] / 252:
            break
        end = x
    return float(gi.max() - start + 1) / max(1, end - start + 1)


def bar_left_s(img, total_s: float = 8 * 3600) -> int | None:
    """Buff Info: the green bar under "Peace Shield" (green = time left, dark grey = used).
    Its white "07:39:28" is read on the graphics card first; else green share x 8 h."""
    import numpy as np
    W, H = img.size
    try:
        from farm import gpu_ocr
        crop = img.crop((int(0.43 * W), int(0.278 * H), int(0.63 * W), int(0.31 * H)))
        crop = crop.resize((crop.width * 3, crop.height * 3))
        from peva.hands.verify import Word
        left = shield_left_s([Word(t, 0, 0, 1, 1) for t, _ in gpu_ocr.lines(crop)])
        if left is not None and left <= total_s + 60:
            return left
    except Exception:  # noqa: BLE001
        pass
    y0, y1 = int(0.288 * H), int(0.300 * H)
    x0, x1 = int(0.43 * W), int(0.63 * W)
    a = np.asarray(img.convert("RGB").crop((x0, y0, x1, y1))).astype(int)
    frac = bar_fraction(a, int(0.05 * W) // 4)
    return None if frac is None else int(frac * total_s)


def shield_8h_icon(img):
    """Buff Info rows: the "8h" shield icon (blue). (x, y) or None."""
    import cv2
    import numpy as np
    from pathlib import Path
    from PIL import Image
    try:
        tpl = np.asarray(Image.open(Path(__file__).with_name("templates") / "shield_8h.png").convert("L"))
    except OSError:
        return None
    W, H = img.size
    sx = W / 1280
    if abs(sx - 1) > 0.02:
        tpl = cv2.resize(tpl, (round(tpl.shape[1] * sx), round(tpl.shape[0] * sx)))
    x0, y0 = int(0.38 * W), int(0.5 * H)
    g = np.asarray(img.convert("L").crop((x0, y0, int(0.5 * W), int(0.9 * H))))
    res = cv2.matchTemplate(g, tpl, cv2.TM_CCOEFF_NORMED)
    _, best, _, at = cv2.minMaxLoc(res)
    if best < 0.8:
        return None
    return x0 + at[0] + tpl.shape[1] / 2, y0 + at[1] + tpl.shape[0] / 2


def shield_left_s(words) -> int | None:
    """Buff Info timer: "07:58:08" (or "1d 07:58:08") -> seconds left; None = no timer."""
    txt = " ".join(w.text for w in words).replace(".", ":")
    m = re.search(r"(?:(\d+)\s*d\s*)?(\d{1,2})\s*:\s*(\d{2})\s*:\s*(\d{2})", txt)
    if not m:
        return None
    d, h, mi, se = (int(x) if x else 0 for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + se

TINT_ON = 25.0                    # mean (R - G) of the left/top screen edges; attack ~45-57, normal <= 18
ALERT_ICON = (0.089, 0.806)       # map: the attack alert, right of the magnifier and the skull
WAREHOUSE = (0.980, 0.879)        # base/map right column
SHIELD_8H = (0.464, 0.489)        # Warehouse -> Items: the 8h shield's cell (2nd in the 4th row)
CITY = (0.498, 0.472)             # map, right after Headquarters/World: our own HQ in the middle
BUFF_BTN = (0.496, 0.613)         # HQ popup: "Buff" (record_20261127_230132)
SHIELD_ROW = (0.612, 0.344)       # Formation: the Peace Shield row (its arrow)
BUFF_CLOSE = (0.605, 0.165)       # Buff Info: X
USE_8H = (0.577, 0.593)           # Buff Info: "Use" on the "8h Peace Shield" row
TIPS_CANCEL = (0.554, 0.583)      # "Further activation will replace the current one" -> Cancel
REPLACE_UNDER_S = 300             # ... but a running shield with less than this left is replaced (no gap)
SAMPLES = 3                       # tinted frames needed (the tint pulses)
COOLDOWN_S = 7.5 * 3600           # after a shield: 8 h of peace
RETRY_S = 60                      # after a failed try: again in a minute (09.12: an attack lands in ~30 s)


def attack_tint(img) -> float:
    """How red the screen edges are (the attack warning pulse). Both the left
    and the right edge must be red: windows in the middle (the red shop) don't count."""
    import numpy as np
    a = np.asarray(img.convert("RGB")).astype(int)
    H, W, _ = a.shape
    k = max(8, W // 32)
    left, right = a[:, :k], a[:, W - k:]
    return float(min((left[..., 0] - left[..., 1]).mean(), (right[..., 0] - right[..., 1]).mean()))


FRAME_ON = 6.0                    # the attack frame's step in redness (attacks 11-13, else <= 1)


def attack_frame(img) -> float:
    """The farm's attack warning (09.12): a red frame over the middle of the screen, from
    x~150 to x~1125, with a sharp edge -- also over any open window, where the swords are
    hidden. The step in redness (R-G) across both of its side edges; the smaller one counts."""
    import numpy as np
    a = np.asarray(img.convert("RGB").resize((1280, 720))).astype(float)
    rg = a[100:640, :, 0] - a[100:640, :, 1]
    left = np.median(rg[:, 158:168]) - np.median(rg[:, 132:142])
    right = np.median(rg[:, 1108:1118]) - np.median(rg[:, 1136:1146])
    return float(min(left, right))


def attack_icons(img):
    """The map's bottom-left alarms (operator 09.12, a real attack): the red siren (intel:
    an attack or a scout) and the red crossed swords (a march coming at the base).
    -> (siren spot or None, swords spot or None)."""
    from farm.heal import find_icon
    # 0.7: the icons glow and pulse in an attack (other icons of that row score <= 0.4)
    return (find_icon(img, "attack_siren.png", 0.7, red=True),
            find_icon(img, "attack_swords.png", 0.7, red=True))


class AttackWatch:
    """Keeps the last tints and sightings of the crossed swords; `alarm()` once enough
    of them say attack. (The tint of a farm attack is weak -- 09.12: 10, the swords are sure.)"""

    def __init__(self) -> None:
        self.tints: list[tuple[float, float]] = []
        self.swords: list[tuple[float, bool]] = []
        self.frames: list[tuple[float, float]] = []
        self.last_try = float("-inf")
        self.last_shield = float("-inf")

    def add(self, tint: float, now: float, swords: bool = False, frame: float = 0.0, siren: bool = False) -> None:
        self.tints = [(t, v) for t, v in self.tints if now - t < 30] + [(now, tint)]
        # the swords count only with the siren beside them: alone they also show for the farm's
        # OWN march -- likely the cause of the needless shield on 09.12 22:28
        self.swords = [(t, v) for t, v in self.swords if now - t < 30] + [(now, bool(swords and siren))]
        self.frames = [(t, v) for t, v in self.frames if now - t < 30] + [(now, frame)]

    def clear(self, now: float) -> None:
        """Forget what was seen (the operator says: no shield now) -- only fresh signs count."""
        self.tints, self.swords, self.frames = [], [], []
        self.last_try = now - RETRY_S + 10        # and not in the next 10 s either

    def alarm(self, now: float) -> bool:
        if now - self.last_shield < COOLDOWN_S or now - self.last_try < RETRY_S:
            return False
        return (sum(v >= TINT_ON for _, v in self.tints) >= SAMPLES or sum(v for _, v in self.swords) >= 2
                or sum(v >= FRAME_ON for _, v in self.frames) >= 2)


def is_8h_shield(words) -> bool:
    """The item popup reads as the 8h Peace Shield ("8h" is often read "Bh").
    Only the popup counts (its title line and below): the grid above it shows the
    24h shield's own "24h" label too (routine_20261127_225658)."""
    title = next((w for w in words if _norm(w.text) == "peace"), None)
    if title is None:
        return False
    pop = [w for w in words if w.cy >= title.cy - title.h]
    keys = [_norm(w.text) for w in pop]
    if "shield" not in keys:
        return False
    eight = any(k in ("8h", "bh", "8n") for k in keys)
    for i, k in enumerate(keys[:-1]):
        if k == "8" and keys[i + 1].startswith("hour"):
            eight = True
    near = [_norm(w.text) for w in pop if abs(w.cy - title.cy) < 2 * title.h]   # the title line
    return eight and not any(k in ("24h", "24", "12h") for k in near)


def intel_kind(words) -> str | None:
    """Personal Intel: "attack", "scout", "troops" (only our marches are hit, the base is not:
    the target line says "My Troops", not "Headquarters" -- no shield) or None when unreadable."""
    keys = [_norm(w.text) for w in words]
    if not any(k.startswith("intel") for k in keys):
        return None
    # 16.12 01:20: "Round 1 Regular Zo..." marching at Farm D -- a zombie wave of an event,
    # not a player: the operator wants the shield only against players
    joined = "".join(keys)
    if "zombie" in joined or "regularzo" in joined or re.search(r"round\d*regular", joined):
        return "zombie"
    # "My Troops" is often read as one word ("mytroops")
    if any("troops" in k for k in keys) and not any("headquart" in k for k in keys):
        return "troops"
    if any(k.startswith("attack") for k in keys):
        return "attack"
    if any(k.startswith("scout") for k in keys):
        return "scout"
    return None


class Shield:
    def __init__(self, routines) -> None:
        from peva.hands.events import Events, EventState
        self.r = routines
        self.ev = Events(routines, EventState.__new__(EventState))     # only its screen-reading helpers
        self.left = None
        self._icon = False

    def run(self, swords: bool = False, red: bool = True) -> bool:
        """True when the 8h shield was used. Always ends back in the chat.
        Shortest way (operator 09.12): the siren / crossed swords sit bottom-left both on the
        map and in our HQ -- tap them at once where we are, read Personal Intel (Headquarters
        or only My Troops), and only then the rest of the steps. The map is a detour only when
        no alarm icon is on the current screen. `swords`: kept for the caller, same way now.
        `red`: the screen pulsed red -- with the game's "Alarm Alert Effect" on Headquarters
        Guards only (operator 09.12) that is an attack on the HQ; without it an unread
        Personal Intel is no reason for the shield (22:46: our troops' fight)."""
        from peva.hands.routines import Gatherer
        r = self.r
        try:
            self._icon = False
            kind = self._intel()                     # here and now: base or map
            if kind is None and not self._icon:
                if Gatherer(r).to_map():
                    kind = self._intel()
                else:
                    r.log.append("tarcza: nie doszłam na mapę")
            if kind == "scout":
                r.log.append("tarcza: to tylko zwiad — nie używam")
                return False
            if kind == "zombie":
                r.log.append("tarcza: idą zombie z wydarzenia, nie gracz — tarczy nie używam")
                return False
            if kind == "troops":
                r.log.append("tarcza: atakują nasze wojsko (My Troops), nie bazę — tarczy nie używam")
                return False
            if kind is None and not red:
                r.log.append("tarcza: Personal Intel nieodczytany, a ekran nie świeci na czerwono — tarczy nie używam")
                return False
            r.log.append("tarcza: " + ("atak na bazę potwierdzony w Personal Intel" if kind == "attack"
                                       else "Personal Intel nieodczytany, ekran pulsuje na czerwono"))
            r._back_out(3)
            ok, self.left = self.ensure()
            return ok
        finally:
            r._back_out(3)
            r.back_to_chat()

    # -- the HQ "Buff" way (record_20261127_230132): shows the time left, never wastes ----------
    def buff_info(self):
        """Map -> our HQ -> "Buff" -> Buff Info. Returns its words, or None."""
        from peva.hands.routines import Gatherer
        from peva.hands.bounty import to_home_base
        r = self.r
        to_home_base(r)                                     # our own map, centred on our HQ
        if not Gatherer(r).to_map():
            r.log.append("tarcza: nie doszłam na mapę")
            return None
        time.sleep(1.0)
        img = r.frame()
        if img is None:
            return None
        W, H = img.size
        r._click(img, (CITY[0] * W, CITY[1] * H), what="nasza baza (mapa)")
        time.sleep(1.3)
        img = r.frame()
        if img is None:
            return None
        words = self.ev._box(img, (0.35 * W, 0.15 * H, 0.65 * W, 0.7 * H))
        from peva.brain.identity import load_identity
        nick = _norm(load_identity().nick or "PEva")
        keys = {_norm(w.text) for w in words}
        # ours: the nick, or the "Buff" button with none of what another player's base offers
        # (the farm's nick may be different from PEva's)
        own = any(nick in _norm(w.text) for w in words) or \
            ("buff" in keys and not keys & {"attack", "scout", "rally", "occupy", "plunder"})
        if not own:
            r.log.append("tarcza: kliknięte miasto to nie nasza baza — nic nie robię")
            r.failure = (img, words, "tarcza — nasza baza")
            return None
        b = next((w for w in words if _norm(w.text) == "buff"), None)
        r._click(img, (b.cx, b.cy - 0.03 * H) if b else (BUFF_BTN[0] * W, BUFF_BTN[1] * H), what="Buff")
        time.sleep(1.5)
        img = r.frame()
        words = self.ev._panel_words(img) if img is not None else []
        if not any(_norm(w.text) == "peace" for w in words):
            r.log.append("tarcza: nie otworzyło się „Buff Info”")
            r.failure = (img, words, "tarcza — Buff Info")
            return None
        return words

    def ensure(self, dry: bool = False, min_left_s: int = 180):
        """The shield on, without waste: Buff Info shows the time left; only when it is
        (almost) out the 8h shield's "Use". -> (ok, seconds left or None)."""
        r = self.r
        try:
            words = self.buff_info()
            if words is None:
                return False, None
            img = r.frame()
            W, H = img.size
            if any(_norm(w.text) in ("formation", "shelter", "frenzy") for w in words):
                # "Buff" opens Formation first: into the Peace Shield row (its arrow), where the
                # timer is big and clear (operator); the row's small timer is only a fallback
                small = shield_left_s(words)
                pw = next((w for w in words if _norm(w.text) == "peace"), None)
                r._click(img, (SHIELD_ROW[0] * W, pw.cy + 0.03 * H) if pw else (SHIELD_ROW[0] * W, SHIELD_ROW[1] * H),
                         what="Peace Shield (Formation)")
                time.sleep(1.5)
                img = r.frame()
                words = self.ev._panel_words(img) if img is not None else []
            else:
                small = None
            top = [w for w in words if w.cy < 0.33 * H]            # the timer bar, not the rows below
            left = shield_left_s(top)
            if left is None and img is not None and any(_norm(w.text) == "activated" for w in words):
                left = bar_left_s(img)                             # the green bar's share of 8 h
            if left is None:
                left = small
            if left is not None and left > min_left_s:
                r.log.append(f"tarcza już jest: zostało {left // 3600} h {left % 3600 // 60} min — nie używam nowej")
                return True, left
            # the rows' outlined titles are not read: the 8h shield is found by its icon
            icon = shield_8h_icon(img)
            use = next((w for w in words if _norm(w.text) == "use" and icon is not None
                        and abs(w.cy - icon[1]) < 0.04 * H and w.cx > 0.55 * W), None)
            peace = icon is not None
            if not peace:
                r.log.append("tarcza: nie widzę wiersza „8h Peace Shield” — nic nie używam")
                r.failure = (img, words, "tarcza — wiersz 8h")
                return False, left
            if dry:
                r.log.append("test: jest wiersz „8h Peace Shield” i jego „Use” — w teście NIE klikam")
                return True, left
            # the 8h row must still be there (same place) in a fresh frame at the very click
            r.v.recheck = lambda im: (lambda at: at is not None and abs(at[1] - icon[1]) < 0.03 * H)(shield_8h_icon(im))
            try:
                clicked = r._click(img, (use.cx, use.cy) if use else (USE_8H[0] * W, icon[1]), what="Use (tarcza 8h)")
            finally:
                r.v.recheck = None
            if not clicked:
                r.log.append("tarcza: „Use” nie kliknięte — nic nie zużyte")
                return False, left
            time.sleep(1.5)
            img = r.frame()
            words = self.ev._panel_words(img) if img is not None else []
            if any(_norm(w.text).startswith("replace") for w in words):
                ok = next((w for w in words if _norm(w.text) in ("confirm", "ok", "yes")
                           and 0.4 * H < w.cy < 0.75 * H), None)
                if left is not None and left <= REPLACE_UNDER_S and ok is not None:
                    # the running one ends in a minute or two: replace it now -- a Cancel and a new
                    # try 2 min later left a gap (12.12 19:03 -> 19:05:25: attacked in between)
                    r._click(img, (ok.cx, ok.cy), what=f"{ok.text} (zastąp kończącą się tarczę)")
                    time.sleep(1.5)
                    img = r.frame()
                    words = self.ev._panel_words(img) if img is not None else []
                    left = shield_left_s([w for w in words if w.cy < 0.33 * H])
                    if left is None and img is not None:
                        left = bar_left_s(img)
                    if left is not None and left >= 7 * 3600:
                        r.log.append(f"tarcza 8h użyta — zastąpiła kończącą się (zostało {left // 3600} h {left % 3600 // 60} min)")
                        return True, left
                    r.log.append("tarcza: po zastąpieniu nie widzę nowego czasu — sprawdź")
                    r.failure = (img, words, "tarcza — po zastąpieniu")
                    return False, left
                # a shield with time left: never replace it (it would waste the time left)
                r._click(img, (TIPS_CANCEL[0] * W, TIPS_CANCEL[1] * H), what="Cancel (nie zastępuję tarczy)")
                r.log.append("tarcza: gra pyta o zastąpienie działającej (kończy się) — Cancel, sprawdzę za 2 min")
                time.sleep(1.0)
                return False, None
            left = shield_left_s([w for w in words if w.cy < 0.33 * H])
            if left is None and img is not None:
                left = bar_left_s(img)
            if left is None or left < 7 * 3600:
                r.log.append("tarcza: po „Use” nie widzę nowego czasu — sprawdź")
                r.failure = (img, words, "tarcza — po Use")
                return False, left
            r.log.append(f"tarcza 8h użyta (zostało {left // 3600} h {left % 3600 // 60} min)")
            return True, left
        finally:
            img = r.frame()
            if img is not None and any(_norm(w.text) == "info" for w in self.ev._panel_words(img)):
                self._click_rel(img, BUFF_CLOSE, "zamknięcie Buff Info")   # its X (only there: on Formation
            r._back_out(2)                                                 # that spot is a row's arrow)
            r.back_to_chat()

    def _click_rel(self, img, rel, what):
        self.r._click(img, (rel[0] * img.width, rel[1] * img.height), what=what)
        time.sleep(0.8)

    def preventive(self, dry: bool = False) -> bool:
        """Busterday: the shield kept on (the operator's Saturday rule). self.left = the
        seconds left afterwards (None when not read)."""
        ok, self.left = self.ensure(dry)
        return ok

    def _intel(self) -> str | None:
        r = self.r
        img = r.frame()
        if img is None:
            return None
        siren, swords = attack_icons(img)
        # the siren -- or the crossed swords (09.12 22:37: only the swords by the search button,
        # and it was our troops' fight, not the base): both open Personal Intel. Never a blind
        # tap at a fixed place.
        # the crossed swords first (operator 09.12 22:49: it tapped the bell/siren instead),
        # the siren only when no swords are seen
        spot = swords if swords is not None else siren
        self._icon = self._icon or spot is not None
        if spot is None:
            r.log.append("tarcza: nie widzę ani syreny, ani mieczy — Personal Intel pomijam")
            return None
        # the icons in that row move (bandage, nurse, ... -- 09.12): never tap one of the
        # hospital's icons taking it for the alarm
        try:
            from farm.heal import find_icon
            for name, kw in (("hospital_icon.png", {"red": True}), ("helmet_icon.png", {"orange": True}),
                             ("heal_help_icon.png", {})):
                at = find_icon(img, name, 0.7, **kw)
                if at is not None and abs(at[0] - spot[0]) < 25 and abs(at[1] - spot[1]) < 25:
                    r.log.append("tarcza: w miejscu alarmu jest ikona szpitala — Personal Intel pomijam")
                    return None
        except ImportError:
            pass
        r._click(img, spot, what="alarm ataku")
        time.sleep(1.5)
        img = r.frame()
        words = self.ev._panel_words(img) if img is not None else []
        kind = intel_kind(words)
        if kind is None and img is not None:
            r.failure = (img, words, "tarcza — Personal Intel nieodczytany")   # to see what it shows
        if not any(_norm(w.text).startswith("intel") for w in words):
            r.log.append("tarcza: po kliknięciu alarmu nie widzę Personal Intel")
            r._back_out(2)
            return None
        if img is not None:
            # out of Personal Intel at once (its back arrow is tinted red: the usual finder misses it)
            from peva.hands.verify import back_arrow_fixed, back_button
            W = img.width
            spot = back_button(img, (int(0.37 * W), int(0.63 * W))) or back_arrow_fixed(img)
            if spot is not None and (kind is not None or any(_norm(w.text) in ("personal", "intel") for w in words)):
                r._click(img, spot, what="wstecz (Personal Intel)")
                time.sleep(0.8)
        return kind

    def _use_shield(self, dry: bool = False) -> bool:
        from peva.hands.routines import has
        r = self.r
        img = r.frame()
        if img is None:
            return False
        spot = None
        from peva.hands.routines import side_button
        words = r._side_words(img)
        spot = side_button(words, "Warehouse", img.width, img.height) or \
            (WAREHOUSE[0] * img.width, WAREHOUSE[1] * img.height)
        r._click(img, spot, what="Warehouse")
        time.sleep(1.5)
        img = r.frame()
        words = self.ev._panel_words(img) if img is not None else []
        if not has(words, "Warehouse", "Items"):
            r.log.append("tarcza: nie otworzył się Warehouse")
            r.failure = (img, words, "tarcza — Warehouse")
            return False
        r._click(img, (SHIELD_8H[0] * img.width, SHIELD_8H[1] * img.height), what="tarcza 8h")
        time.sleep(1.0)
        img = r.frame()
        words = self.ev._panel_words(img) if img is not None else []
        if not is_8h_shield(words):
            r.log.append("tarcza: okienko przedmiotu to nie „8h Peace Shield” — nic nie używam")
            r.failure = (img, words, "tarcza — okienko przedmiotu")
            return False
        title = next(w for w in words if _norm(w.text) == "peace")
        use = [w for w in words if _norm(w.text) == "use" and title.cy < w.cy < title.cy + 0.15 * img.height]
        if len(use) != 1:
            r.log.append("tarcza: nie widzę jednego „Use” pod opisem tarczy")
            r.failure = (img, words, "tarcza — Use")
            return False
        if dry:
            r.log.append("test: jest „8h Peace Shield” i jego „Use” — w teście NIE klikam")
            return True
        r._click(img, (use[0].cx, use[0].cy), what="Use (tarcza 8h)")
        time.sleep(1.5)
        img = r.frame()
        words = self.ev._panel_words(img) if img is not None else []
        if is_8h_shield(words):
            r.log.append("tarcza: po „Use” okienko dalej jest — nie wiem, czy zadziałało")
            r.failure = (img, words, "tarcza — po Use")
            return False
        r.log.append("tarcza 8h użyta")
        return True
