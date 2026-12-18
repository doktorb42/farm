"""Check an uncertain message or nick with the game's own "Copy" buttons.

OCR can misread a nick (DOKT0RB) or a message. The game can tell exactly:

  message: click the bubble once -> bottom sheet Copy / Translate / Reply /
           Report / Mention -> Copy -> read the clipboard -> close the sheet;
  nick:    click the avatar -> "Their Profile" -> blue "..." -> "Survivor
           Profile" -> Copy (in the Survivor row) -> read clipboard -> close.

Every click is aimed at what the eyes SEE on a fresh frame (OCR word boxes),
never at fixed coordinates, and each screen is checked before the click:
the message sheet must show all four of Copy/Translate/Reply/Report, the
survivor screen must show its title and the Survivor row, and nothing is
clicked near "Report", "Delete" or "Blacklist". Anything unexpected ->
close and stop. The operator's clipboard text is put back afterwards.

All OS access is injected (os layer, window binding, fresh frames, OCR,
clipboard), so the logic is testable without Windows.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

import cv2
import numpy as np

SENTINEL = "⁣peva-copy-check⁣"     # invisible marker: "nothing was copied yet"
DANGER = ("report", "delete", "blacklist", "block")


@dataclass(frozen=True)
class Word:
    text: str
    x: float
    y: float
    w: float
    h: float

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


def _norm(t: str) -> str:
    return "".join(c for c in t.lower() if c.isalnum())


def find(words, label: str) -> list[Word]:
    key = _norm(label)
    return [w for w in words if _norm(w.text) == key]


def _one(words, label: str) -> Word | None:
    hits = find(words, label)
    return hits[0] if len(hits) == 1 else None


def message_menu_copy(words) -> tuple[float, float] | None:
    """Copy button of the message sheet - only if the whole sheet is there."""
    need = {k: _one(words, k) for k in ("Copy", "Translate", "Reply", "Report")}
    if any(v is None for v in need.values()):
        return None
    c, t, rp, rep = need["Copy"], need["Translate"], need["Reply"], need["Report"]
    # layout: Copy | Translate on one row, Reply | Report below; Copy left of Translate
    if not (abs(c.cy - t.cy) < 2 * c.h and c.cx < t.cx and rp.cy > c.cy and abs(rp.cy - rep.cy) < 2 * c.h):
        return None
    return c.cx, c.cy


def message_menu_button(words, label: str) -> tuple[float, float] | None:
    """Another button of the same message sheet (Translate / Reply) - only
    when the whole sheet is recognised (same checks as Copy)."""
    if message_menu_copy(words) is None or label not in ("Translate", "Reply"):
        return None
    w = _one(words, label)
    return (w.cx, w.cy) if w else None


def reply_bar(words, H: int, quote: str) -> bool:
    """The grey "nick: quoted text" bar above the text box after Reply."""
    want = {_norm(t) for t in quote.split() if len(_norm(t)) >= 3}
    near = [w for w in words if 0.82 * H <= w.cy <= 0.93 * H]
    got = {_norm(w.text) for w in near}
    return bool(want) and len(want & got) >= max(1, min(2, len(want)))


def is_their_profile(words) -> Word | None:
    for w in find(words, "Their"):
        if any(abs(p.cy - w.cy) < w.h and 0 < p.x - w.x < 8 * w.h for p in find(words, "Profile")):
            return w
    return None


def survivor_copy(words) -> tuple[float, float] | None:
    """Copy button in the "Survivor" row of the Survivor Profile screen."""
    title = [w for w in find(words, "Survivor")
             if any(abs(p.cy - w.cy) < w.h and 0 < p.x - w.x < 8 * w.h for p in find(words, "Profile"))]
    friends = find(words, "Friends")
    if len(title) != 1 or not friends:
        return None
    # the "Survivor" row label: first one under the title, above "Friends"
    # ("The survivor cannot see my posts" further down says it too)
    nxt = min(friends, key=lambda f: f.y)
    rows = [w for w in find(words, "Survivor") if w not in title and title[0].cy < w.cy < nxt.cy]
    if len(rows) != 1:
        return None
    row = rows[0]
    if not (title[0].cy < row.cy < nxt.cy):
        return None
    copies = [c for c in find(words, "Copy") if row.y - row.h <= c.cy <= nxt.y and c.cx > row.cx]
    if len(copies) != 1:
        return None
    c = copies[0]
    for w in words:      # nothing dangerous on the same height
        if any(d in _norm(w.text) for d in DANGER) and abs(w.cy - c.cy) < 2 * c.h:
            return None
    return c.cx, c.cy


def profile_dots(image, title: Word) -> tuple[float, float] | None:
    """Blue square "..." button right of the "Their Profile" title."""
    arr = np.asarray(image.convert("RGB"))
    H, W = arr.shape[:2]
    y0, y1 = int(max(0, title.y - 2 * title.h)), int(min(H, title.y + 3 * title.h))
    x0, x1 = int(title.x), int(min(W, title.x + 20 * title.h))
    if y1 <= y0 or x1 <= x0:
        return None
    hsv = cv2.cvtColor(arr[y0:y1, x0:x1], cv2.COLOR_RGB2HSV)
    m = ((hsv[..., 0] >= 100) & (hsv[..., 0] <= 125) & (hsv[..., 1] > 110) & (hsv[..., 2] > 140)).astype(np.uint8)
    n, _, stats, cents = cv2.connectedComponentsWithStats(m, 8)
    best = None
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area < 0.5 * title.h * title.h or not (0.6 < w / max(1, h) < 1.7):
            continue
        if best is None or area > best[0]:
            best = (area, x0 + cents[i][0], y0 + cents[i][1])
    return (best[1], best[2]) if best else None


def newest_other(layout, rect, img):
    """(bubble centre, avatar centre) of the newest whole message from the
    other person, in full-frame pixels; None if there is none on screen."""
    if layout is None or rect is None or img is None:
        return None
    x0, y0, _, _ = rect.bounds(*img.size)
    cands = [b for b in layout.bubbles
             if b.side == "other" and b.kind == "message" and not b.cut and b.name_box is not None]
    if not cands:
        return None
    b = max(cands, key=lambda b: b.box.y)
    bubble = (x0 + b.box.x + min(b.box.w / 2, 40), y0 + b.box.y + b.box.h / 2)
    avatar = (x0 + b.box.x / 2, y0 + (b.name_box.y + b.box.y + b.box.h / 2) / 2)
    return bubble, avatar


def in_chat(words) -> bool:
    """The chat is on screen: its text box placeholder or its tab row."""
    tap = bool(find(words, "Tap")) and bool(find(words, "enter"))
    tabs = bool(find(words, "Duel")) and bool(find(words, "World")) and bool(find(words, "Alliance"))
    return tap or tabs


def survivor_title(words) -> Word | None:
    t = [w for w in find(words, "Survivor")
         if any(abs(p.cy - w.cy) < w.h and 0 < p.x - w.x < 8 * w.h for p in find(words, "Profile"))]
    return t[0] if len(t) == 1 else None


def _blob(img, box, mask_fn, min_area: float):
    arr = np.asarray(img.convert("RGB"))
    H, W = arr.shape[:2]
    x0, y0, x1, y1 = (int(max(0, box[0])), int(max(0, box[1])), int(min(W, box[2])), int(min(H, box[3])))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    hsv = cv2.cvtColor(arr[y0:y1, x0:x1], cv2.COLOR_RGB2HSV)
    m = mask_fn(hsv).astype(np.uint8)
    n, _, st, cents = cv2.connectedComponentsWithStats(m, 8)
    best = None
    for i in range(1, n):
        w, h, area = st[i, 2], st[i, 3], st[i, 4]
        if area < min_area or not (0.6 < w / max(1, h) < 1.7):
            continue
        if best is None or area > best[0]:
            best = (area, x0 + cents[i][0], y0 + cents[i][1])
    return (best[1], best[2]) if best else None


def white_close(img, title: Word) -> tuple[float, float] | None:
    """White X at the right end of the "Survivor Profile" title bar."""
    h = title.h
    box = (title.x + title.w + 3 * h, title.y - 1.5 * h, title.x + title.w + 16 * h, title.y + 2.5 * h)
    return _blob(img, box, lambda v: (v[..., 2] > 215) & (v[..., 1] < 50), 0.4 * h * h)


def red_close(img, title: Word) -> tuple[float, float] | None:
    """Red square X button above and right of the "Their Profile" title."""
    h = title.h
    box = (title.x + 8 * h, title.y - 6 * h, title.x + 26 * h, title.y)
    return _blob(img, box, lambda v: ((v[..., 0] <= 8) | (v[..., 0] >= 170)) & (v[..., 1] > 120) & (v[..., 2] > 120),
                 1.5 * h * h)


# -- Private Chat list: open a conversation with an unread approved person ----
import re as _re

_TAG = _re.compile(r"^\[[^\]]*\]")


def red_dots(img, box) -> list[tuple[float, float]]:
    """The game's small red "new" dots inside `box` (x0, y0, x1, y1 in px)."""
    import numpy as np
    arr = np.asarray(img.convert("RGB"))
    H, W = arr.shape[:2]
    x0, y0, x1, y1 = (int(max(0, box[0])), int(max(0, box[1])), int(min(W, box[2])), int(min(H, box[3])))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return []
    sub = arr[y0:y1, x0:x1].astype(np.int32)
    m = ((sub[..., 0] > 190) & (sub[..., 1] < 80) & (sub[..., 2] < 80)).astype(np.uint8)
    n, _, st, cents = cv2.connectedComponentsWithStats(m, 8)
    out = []
    for i in range(1, n):
        w, h, area = st[i, 2], st[i, 3], st[i, 4]
        if 6 <= w <= 16 and 4 <= h <= 14 and area >= 30:
            out.append((x0 + cents[i][0], y0 + cents[i][1]))
    return out


def unread_rows(img, words, is_approved, panel: tuple[int, int],
                need_dot: bool = True) -> list[tuple[str, tuple[float, float]]]:
    """Rows of the Private Chat LIST whose nick is approved (exact, after the
    alliance tag) and that carry a red "new message" dot - at the right end
    of the nick line (pinned rows) or right after the message preview.
    Returns (nick, where to click: the row's message preview)."""
    x0, x1 = panel
    pw = x1 - x0
    out = []
    for k, w in enumerate(words):
        if w.x < x0 + 0.15 * pw or w.cy < 0.2 * img.height:
            continue
        # nicks with spaces ("Cute Face") come from OCR as separate words: try 1-3 words of the same line
        same_line = [w]
        for nxt in words[k + 1:k + 3]:
            prev = same_line[-1]
            if abs(nxt.cy - w.cy) < 0.6 * w.h and 0 <= nxt.x - (prev.x + prev.w) < 2.5 * w.h:
                same_line.append(nxt)
            else:
                break
        name = None
        for n in range(len(same_line), 0, -1):
            cand = _TAG.sub("", " ".join(t.text.strip() for t in same_line[:n]))
            if cand and is_approved(cand):
                name = cand
                break
        if name is None:
            continue
        # the row: nick line + preview line under it; avatars (with red hearts) excluded
        if not need_dot or red_dots(img, (x0 + 0.2 * pw, w.cy - 12, x1, w.cy + 2.6 * w.h)):
            out.append((name, (x0 + 0.5 * pw, w.cy + 1.4 * w.h)))
    return out


def on_list(words, H: int) -> bool:
    """The Private Chat LIST: its Private/Group switch is at the top."""
    top_group = any(_norm(w.text).startswith("group") and w.cy < 0.3 * H for w in words)
    top_private = any(_norm(w.text).startswith("private") and w.cy < 0.3 * H for w in words)
    start_button = any(_norm(w.text) == "start" and w.cy > 0.8 * H for w in words)   # "Start Group Chat"
    return (top_group and top_private) or start_button


def in_conversation(words, H: int, nick: str | None = None) -> bool:
    """An open conversation: no list switch, the text box at the bottom,
    and (if given) the partner's name as the title at the top."""
    if on_list(words, H) or find(words, "Start"):
        return False
    box = any(w.cy > 0.85 * H for w in find(words, "Tap"))
    title = nick is None or any(w.cy < 0.25 * H for w in find(words, nick))
    return box and title


def back_arrow_fixed(img) -> tuple[float, float] | None:
    """The round back arrow at its usual place (bottom-left of a centre window), found by its
    bright pixels -- also when the attack's red frame tints it (09.12: Personal Intel)."""
    import numpy as np
    W, H = img.size
    x, y = 0.392 * W, 0.95 * H
    s = W / 1280
    a = np.asarray(img.convert("RGB").crop((int(x - 16 * s), int(y - 16 * s), int(x + 16 * s), int(y + 16 * s)))).astype(int)
    return (x, y) if (a.min(axis=2) > 200).sum() >= 40 * s * s else None


def back_button(img, panel: tuple[int, int]) -> tuple[float, float] | None:
    """White arrow of the round back button, bottom-left of the chat panel."""
    x0, x1 = panel
    H = img.height
    # only the left 16 %: further right starts the white "Tap to enter text" box (Alliance / World chat)
    return _blob(img, (x0, 0.9 * H, x0 + 0.16 * (x1 - x0), H),
                 lambda v: (v[..., 2] > 225) & (v[..., 1] < 35), 60)


class Verifier:
    def __init__(self, os_layer, bound, frame_after, ocr_words, clipboard, wait_s: float = 3.0,
                 region=None, look_s: float = 2.5) -> None:
        self.os = os_layer            # WinInput-like: foreground/cursor/activate/move/click/escape
        self.bound = bound            # () -> (hwnd, (l, t, r, b)) of the verified PEva window, or None
        self.frame_after = frame_after  # (monotonic t, timeout) -> PIL image sampled after t, or None
        self.ocr_words = ocr_words    # (PIL image) -> list[Word] in image pixels
        self.clip = clipboard         # get_text() -> str | None ; set_text(str) -> bool
        self.wait_s = wait_s
        self.log: list[str] = []
        self._ours: set = set()
        self.region = region          # (x0, x1) fractions of the width to read (the chat panel), or None
        self.look_s = look_s          # how long to keep looking for an expected screen (animations)
        self.failure = None           # (image, words, what) of the last screen that didn't match
        self.row_dots = 0             # red dots seen in the list rows by the last open_unread
        self.insist = False           # True (the shield): a moved mouse -> wait for it to stop, click again
        self.recheck = None           # (img) -> bool: a fresh frame must still show the target
                                      # right before the click (the shield's Use: 09.12 22:56 the
                                      # operator closed Buff Info and the tap went to the map)

    # -- helpers ---------------------------------------------------------------
    def _screen(self, img, x: float, y: float, client) -> tuple[int, int]:
        l, t, r, b = client
        return round(l + x * (r - l) / img.width), round(t + y * (b - t) / img.height)

    def _read(self, img):
        """OCR of the chat panel only, enlarged x2 (small button labels)."""
        if self.region is None:
            return self.ocr_words(img)
        x0, x1 = int(self.region[0] * img.width), int(self.region[1] * img.width)
        crop = img.crop((x0, 0, x1, img.height))
        crop = crop.resize((crop.width * 2, crop.height * 2))
        return [Word(w.text, x0 + w.x / 2, w.y / 2, w.w / 2, w.h / 2) for w in self.ocr_words(crop)]

    def _look(self, after: float, pause: float = 0.45):
        time.sleep(pause)
        img = self.frame_after(after, self.wait_s)
        return (img, self._read(img)) if img is not None else (None, [])

    def _look_for(self, after: float, found, what: str, pause: float = 0.45):
        """Fresh frames until `found(img, words)` gives something (the game
        animates popups in), at most `look_s`. None -> remember the last screen."""
        end = time.monotonic() + self.look_s
        time.sleep(pause)
        img, words = None, []
        while True:
            img = self.frame_after(after, self.wait_s)
            if img is None:
                break
            words = self._read(img)
            hit = found(img, words)
            if hit is not None:
                return img, words, hit
            if time.monotonic() > end:
                break
            after = time.monotonic()
        self.failure = (img, words, what)
        return img, words, None

    def _click(self, hwnd, at: tuple[int, int]) -> bool:
        if self.os.foreground() != hwnd:
            self.log.append("gra nie jest na wierzchu")
            return False
        self.os.move(*at)
        time.sleep(0.12)
        if self.os.cursor() != at and self.insist:
            # the shield is top 1 (operator 09.12: both shield tries failed while he was attacking
            # the farm from his main on the same PC): wait for a still mouse, then the click again
            end = time.monotonic() + 8.0
            while self.os.cursor() != at and time.monotonic() < end:
                last = self.os.cursor()
                time.sleep(0.3)
                if self.os.cursor() == last and self.os.foreground() == hwnd:
                    self.os.move(*at)
                    time.sleep(0.08)
        if self.os.cursor() != at:
            self.log.append("ruszyłeś myszą — przerwane")
            return False
        if self.recheck is not None:
            img = self.frame_after(time.monotonic(), self.wait_s)
            if img is None or not self.recheck(img):
                self.log.append("ekran się zmienił tuż przed kliknięciem — nie klikam")
                return False
        self.os.click()
        return True

    def _close(self, hwnd, still_open) -> bool:
        """Escape until `still_open(words)` is False (at most 3 tries)."""
        for _ in range(3):
            if self.os.foreground() != hwnd:
                return False
            t = time.monotonic()
            self.os.escape()
            img, words = self._look(t, 0.5)
            if img is not None and not still_open(words):
                return True
        self.log.append("nie udało się zamknąć okienka gry")
        return False

    def _close_profiles(self, hwnd, client) -> bool:
        """Survivor Profile (white X), then Their Profile (red X); each click
        only after seeing that screen's title. Done only when the CHAT is
        seen again (a frame in the middle of an animation shows neither
        title, which is not proof of being back). Escape as a last resort."""
        img = None
        for _ in range(8):
            if self.os.foreground() != hwnd:
                return False
            img, words = self._look(time.monotonic(), 0.45)
            if img is None:
                return False
            st, tp = survivor_title(words), is_their_profile(words)
            if st is None and tp is None:
                if in_chat(words):
                    return True
                continue                                       # animation: look again
            spot = white_close(img, st) if st is not None else red_close(img, tp)
            which = "Survivor Profile (biały X)" if st is not None else "Their Profile (czerwony X)"
            if spot is None:
                self.log.append(f"nie widzę X: {which} — Escape")
                self.os.escape()
                continue
            self.log.append(f"zamykam {which}")
            at = self._screen(img, *spot, client)
            self._ours.add(at)
            if not self._click(hwnd, at):
                return False
        self.log.append("nie udało się zamknąć profilu")
        if img is not None:
            self.failure = (img, words, "powrót do czatu")
        return False

    def _run(self, steps) -> str | None:
        bound = self.bound()
        if bound is None:
            self.log.append("okno PEvy niezweryfikowane")
            return None
        hwnd, client = bound
        saved = self.clip.get_text()
        prev_fg, prev_cursor = self.os.foreground(), self.os.cursor()
        try:
            if not self.os.activate(hwnd) or self.bound() is None:
                self.log.append("nie udało się aktywować okna PEvy")
                return None
            if not self.clip.set_text(SENTINEL):
                self.log.append("schowek zajęty")
                return None
            return steps(hwnd, client)
        finally:
            if saved is not None:
                self.clip.set_text(saved)
            if self.os.cursor() in self._ours:
                self.os.move(*prev_cursor)
                if prev_fg and prev_fg != hwnd:
                    self.os.activate(prev_fg)

    def _read_clip(self) -> str | None:
        for _ in range(10):
            got = self.clip.get_text()
            if got and got != SENTINEL:
                return got.strip()
            time.sleep(0.1)
        self.log.append("Copy nic nie skopiowało")
        return None

    # -- public ----------------------------------------------------------------
    def refresh_list(self, img, other_tab: tuple[float, float], private_tab: tuple[float, float]) -> bool:
        """The list shows a red dot on "Private Chat" but no row has one:
        the game hasn't drawn them yet. Friend Post and back reloads the list."""
        if not self.click_tab(img, other_tab, lambda w, h: not on_list(w, h)):
            return False
        time.sleep(0.4)
        return self.click_tab(img, private_tab, on_list)

    def clear_groups(self, img, group_half: tuple[float, float], private_half: tuple[float, float],
                     panel: tuple[int, int]) -> int:
        """Group Chat has a red dot: open each group with a dot once (so the
        dot stops hiding new private messages), back ONCE to the group list,
        then back to Private Chat. Nothing is written in groups."""
        opened = 0
        if not self.click_tab(img, group_half, on_list):
            return 0
        pw = panel[1] - panel[0]
        for _ in range(3):
            shot = self.frame_after(time.monotonic() - 0.2, self.wait_s)
            if shot is None:
                break
            dots = red_dots(shot, (panel[0] + 0.2 * pw, 0.24 * shot.height, panel[1], 0.92 * shot.height))
            if not dots:
                break
            row = (panel[0] + 0.5 * pw, dots[0][1])
            if not self.click_tab(shot, row, lambda w, h: in_conversation(w, h)):
                break
            opened += 1
            time.sleep(0.8)
            shot = self.frame_after(time.monotonic() - 0.2, self.wait_s)
            if shot is None or not self.back_to_list(shot):     # one press of the back arrow only
                self.log.append("nie wróciłam z grupy do listy")
                return opened
        self.click_tab(img, private_half, on_list)
        return opened

    def click_tab(self, img, spot: tuple[float, float], expect) -> bool:
        """Click a chat tab / the Private Chat half of the switch and wait
        until `expect(words, H)` holds."""
        self.log = []
        self._ours = set()
        bound = self.bound()
        if bound is None:
            return False
        hwnd, client = bound
        prev_fg, prev_cursor = self.os.foreground(), self.os.cursor()
        try:
            if not self.os.activate(hwnd) or self.bound() is None:
                return False
            at = self._screen(img, *spot, client)
            self._ours.add(at)
            t = time.monotonic()
            if not self._click(hwnd, at):
                return False
            shot, words, ok = self._look_for(t, lambda i, w: True if expect(w, i.height) else None, "zakładka")
            if ok is None:
                self.log.append("po kliknięciu zakładki nie widzę oczekiwanego ekranu")
                return False
            return True
        finally:
            if self.os.cursor() in self._ours:
                self.os.move(*prev_cursor)
                if prev_fg and prev_fg != hwnd:
                    self.os.activate(prev_fg)

    def type_into(self, img, spot: tuple[float, float], text: str) -> bool:
        """Tap a text field of the game (picture px), empty it, type `text`. Stops when the
        operator moves the mouse or another window comes up."""
        self.log = []
        bound = self.bound()
        if bound is None:
            return False
        hwnd, client = bound
        prev_fg, prev_cursor = self.os.foreground(), self.os.cursor()
        at = self._screen(img, *spot, client)
        try:
            if not self.os.activate(hwnd) or self.bound() is None:
                return False
            if not self._click(hwnd, at):
                return False
            time.sleep(0.45)
            self.os.clear_field()
            time.sleep(0.05)
            if hasattr(self.os, "backspace"):
                self.os.backspace(6)                  # if Ctrl+A is not taken: the old number away
            ok = self.os.type_text(str(text), lambda: self.os.foreground() == hwnd and self.os.cursor() == at)
            if not ok:
                self.log.append("ruszyłeś myszą albo zmieniło się okno — przerwane")
            return ok
        finally:
            if self.os.cursor() == at:
                self.os.move(*prev_cursor)
                if prev_fg and prev_fg != hwnd:
                    self.os.activate(prev_fg)

    def drag(self, img, start: tuple[float, float], end: tuple[float, float], steps: int = 12,
             hold: float = 0.15) -> bool:
        """Press at `start`, slide to `end`, let go (a swipe: carousels, the
        Event Center tab strip). Picture px. Stops when the operator moves the mouse."""
        self.log = []
        bound = self.bound()
        if bound is None:
            return False
        hwnd, client = bound
        prev_fg, prev_cursor = self.os.foreground(), self.os.cursor()
        a, b = self._screen(img, *start, client), self._screen(img, *end, client)
        pressed = False
        try:
            if not self.os.activate(hwnd) or self.bound() is None or self.os.foreground() != hwnd:
                return False
            self.os.move(*a)
            time.sleep(0.12)
            if self.os.cursor() != a:
                self.log.append("ruszyłeś myszą — przerwane")
                return False
            self.os.press()
            pressed = True
            time.sleep(0.08)
            for i in range(1, steps + 1):
                p = (round(a[0] + (b[0] - a[0]) * i / steps), round(a[1] + (b[1] - a[1]) * i / steps))
                self.os.move(*p)
                time.sleep(0.03)
                if self.os.cursor() != p:
                    self.log.append("ruszyłeś myszą — przerwane")
                    return False
            time.sleep(hold)                       # hold still a moment: a fling would overshoot
            return True
        finally:
            if pressed:
                self.os.release()
            if self.os.cursor() == b:
                self.os.move(*prev_cursor)
                if prev_fg and prev_fg != hwnd:
                    self.os.activate(prev_fg)

    def open_row(self, img, nick: str) -> str | None:
        """On the Private Chat list: open `nick`'s conversation (no red dot
        needed) - PEva starting a chat. Exact nick after the alliance tag."""
        return self.open_unread(img, lambda n: n == nick, need_dot=False)

    def open_unread(self, img, is_approved, need_dot: bool = True) -> str | None:
        """On the Private Chat list: open the first approved person's
        conversation that has a new message. Returns the nick or None."""
        self.log = []
        self._ours = set()
        bound = self.bound()
        if bound is None or self.region is None:
            self.log.append("okno PEvy niezweryfikowane")
            return None
        hwnd, client = bound
        panel = (int(self.region[0] * img.width), int(self.region[1] * img.width))
        words = self._read(img)
        self.row_dots = 0
        if not on_list(words, img.height):
            return None
        pw = panel[1] - panel[0]
        self.row_dots = len(red_dots(img, (panel[0] + 0.2 * pw, 0.24 * img.height, panel[1], 0.92 * img.height)))
        rows = unread_rows(img, words, is_approved, panel, need_dot=need_dot)
        if not rows:
            return None
        nick, spot = rows[0]
        prev_fg, prev_cursor = self.os.foreground(), self.os.cursor()
        try:
            if not self.os.activate(hwnd) or self.bound() is None:
                return None
            at = self._screen(img, *spot, client)
            self._ours.add(at)
            t = time.monotonic()
            if not self._click(hwnd, at):
                return None
            shot, words, ok = self._look_for(
                t, lambda i, w: True if in_conversation(w, i.height, nick) else None, f"rozmowa z {nick}")
            if ok is None:
                self.log.append(f"nie otworzyła się rozmowa z {nick}")
                return None
            return nick
        finally:
            if self.os.cursor() in self._ours:
                self.os.move(*prev_cursor)
                if prev_fg and prev_fg != hwnd:
                    self.os.activate(prev_fg)

    def back_to_list(self, img) -> bool:
        """From an open conversation back to the Private Chat list (the round
        back arrow). Never pressed anywhere else: on the list the same
        button would close the whole chat."""
        self.log = []
        self._ours = set()
        bound = self.bound()
        if bound is None or self.region is None:
            return False
        hwnd, client = bound
        words = self._read(img)
        if not in_conversation(words, img.height):
            self.log.append("to nie jest otwarta rozmowa — nie cofam")
            return False
        panel = (int(self.region[0] * img.width), int(self.region[1] * img.width))
        spot = back_button(img, panel)
        if spot is None:
            self.log.append("nie widzę przycisku powrotu")
            return False
        prev_fg, prev_cursor = self.os.foreground(), self.os.cursor()
        try:
            if not self.os.activate(hwnd) or self.bound() is None:
                return False
            at = self._screen(img, *spot, client)
            self._ours.add(at)
            t = time.monotonic()
            if not self._click(hwnd, at):
                return False
            shot, words, ok = self._look_for(t, lambda i, w: True if on_list(w, i.height) else None, "lista")
            if ok is None:
                self.log.append("po cofnięciu nie widzę listy Private Chat")
                return False
            return True
        finally:
            if self.os.cursor() in self._ours:
                self.os.move(*prev_cursor)
                if prev_fg and prev_fg != hwnd:
                    self.os.activate(prev_fg)

    def wheel_at(self, img, point: tuple[float, float], notches: int) -> bool:
        """Mouse wheel at `point` (picture px); negative = towards the user
        (map: zoom out). Stops when the operator moves the mouse."""
        self.log = []
        bound = self.bound()
        if bound is None:
            return False
        hwnd, client = bound
        prev_fg, prev_cursor = self.os.foreground(), self.os.cursor()
        at = self._screen(img, *point, client)
        try:
            if not self.os.activate(hwnd) or self.bound() is None:
                return False
            self.os.move(*at)
            time.sleep(0.12)
            if self.os.cursor() != at or self.os.foreground() != hwnd:
                self.log.append("ruszyłeś myszą — przerwane")
                return False
            for _ in range(abs(notches)):
                self.os.wheel(1 if notches > 0 else -1)
                time.sleep(0.05)
            time.sleep(0.6)
            return True
        finally:
            if self.os.cursor() == at:
                self.os.move(*prev_cursor)
                if prev_fg and prev_fg != hwnd:
                    self.os.activate(prev_fg)

    def scroll_down(self, img, point: tuple[float, float], notches: int = 10) -> bool:
        """Wheel the chat list down (newest message cut at the bottom).
        `point` = a spot inside the chat list in `img` pixels. No clicks."""
        self.log = []
        self._ours = set()
        bound = self.bound()
        if bound is None:
            self.log.append("okno PEvy niezweryfikowane")
            return False
        hwnd, client = bound
        prev_fg, prev_cursor = self.os.foreground(), self.os.cursor()
        at = self._screen(img, *point, client)
        try:
            if not self.os.activate(hwnd) or self.bound() is None:
                self.log.append("nie udało się aktywować okna PEvy")
                return False
            self.os.move(*at)
            time.sleep(0.12)
            if self.os.cursor() != at or self.os.foreground() != hwnd:
                self.log.append("ruszyłeś myszą — przerwane")
                return False
            for _ in range(notches):
                self.os.wheel(-1)
                time.sleep(0.02)
            time.sleep(0.3)
            return True
        finally:
            if self.os.cursor() == at:
                self.os.move(*prev_cursor)
                if prev_fg and prev_fg != hwnd:
                    self.os.activate(prev_fg)

    def _menu_action(self, img, bubble_xy, label: str, hwnd, client) -> bool:
        at = self._screen(img, *bubble_xy, client)
        self._ours.add(at)
        t = time.monotonic()
        if not self._click(hwnd, at):
            return False
        shot, words, spot = self._look_for(t, lambda i, w: message_menu_button(w, label), "menu wiadomości", 0.35)
        if spot is None:
            self.log.append(f"nie widzę menu z „{label}”")
            self._close(hwnd, lambda w: message_menu_copy(w) is not None)
            return False
        at = self._screen(shot, *spot, client)
        self._ours.add(at)
        return self._click(hwnd, at)

    def translate_message(self, img, bubble_xy: tuple[float, float]) -> bool:
        """Bubble -> Translate: the game adds the translation inside the
        bubble, under a line; the eyes then read both."""
        self.log = []
        self._ours = set()
        bound = self.bound()
        if bound is None:
            return False
        hwnd, client = bound
        prev_fg, prev_cursor = self.os.foreground(), self.os.cursor()
        try:
            if not self.os.activate(hwnd) or self.bound() is None:
                return False
            ok = self._menu_action(img, bubble_xy, "Translate", hwnd, client)
            time.sleep(0.8)                                   # let the translation appear
            return ok
        finally:
            if self.os.cursor() in self._ours:
                self.os.move(*prev_cursor)
                if prev_fg and prev_fg != hwnd:
                    self.os.activate(prev_fg)

    def attach_reply(self, img, bubble_xy: tuple[float, float], quote: str) -> bool:
        """Bubble -> Reply, then check the quote bar above the text box.
        Called by the hands right before typing (window already active);
        no cursor/window restore here - the sending continues."""
        self.log = []
        self._ours = set()
        bound = self.bound()
        if bound is None:
            return False
        hwnd, client = bound
        if not self._menu_action(img, bubble_xy, "Reply", hwnd, client):
            return False
        shot, words, ok = self._look_for(time.monotonic(), lambda i, w: True if reply_bar(w, i.height, quote)
                                         else None, "pasek Reply", 0.4)
        if ok is None:
            self.log.append("nie widzę paska z cytatem — wysyłam bez Reply")
            return False
        return True

    def copy_message(self, img, bubble_xy: tuple[float, float]) -> str | None:
        """`bubble_xy` = centre of the message bubble in `img` pixels."""
        self.log = []
        self.failure = None
        self._ours: set = set()

        def steps(hwnd, client):
            at = self._screen(img, *bubble_xy, client)
            self._ours.add(at)
            t = time.monotonic()
            if not self._click(hwnd, at):
                return None
            shot, words, spot = self._look_for(t, lambda i, w: message_menu_copy(w), "menu wiadomości", 0.35)
            if spot is None:
                self.log.append("nie widzę menu Copy/Translate/Reply/Report")
                self._close(hwnd, lambda w: message_menu_copy(w) is not None)
                return None
            at = self._screen(shot, *spot, client)
            self._ours.add(at)
            if not self._click(hwnd, at):
                return None
            text = self._read_clip()
            shot, words = self._look(time.monotonic(), 0.3)
            if message_menu_copy(words) is not None:          # sheet stayed open
                self._close(hwnd, lambda w: message_menu_copy(w) is not None)
            return text

        return self._run(steps)

    def copy_nick(self, img, avatar_xy: tuple[float, float]) -> str | None:
        """`avatar_xy` = centre of the sender's avatar in `img` pixels."""
        self.log = []
        self.failure = None
        self._ours = set()

        def steps(hwnd, client):
            at = self._screen(img, *avatar_xy, client)
            self._ours.add(at)
            t = time.monotonic()
            if not self._click(hwnd, at):
                return None
            def dots_of(i, w):
                title = is_their_profile(w)
                return profile_dots(i, title) if title is not None else None
            shot, words, dots = self._look_for(t, dots_of, "profil gracza", 0.5)
            if dots is None:
                self.log.append("nie widzę profilu z przyciskiem „…”")
                self._close_profiles(hwnd, client)
                return None
            at = self._screen(shot, *dots, client)
            self._ours.add(at)
            t = time.monotonic()
            if not self._click(hwnd, at):
                return None
            shot, words, spot = self._look_for(t, lambda i, w: survivor_copy(w), "Survivor Profile", 0.45)
            if spot is None:
                self.log.append("nie widzę „Survivor Profile” z przyciskiem Copy")
                self._close_profiles(hwnd, client)
                return None
            at = self._screen(shot, *spot, client)
            self._ours.add(at)
            if not self._click(hwnd, at):
                return None
            text = self._read_clip()
            self._close_profiles(hwnd, client)
            return text

        return self._run(steps)
