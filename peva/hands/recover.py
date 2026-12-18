"""Getting back to the chat when the game shows something else.

While PEva is alone (autonomy on, operator AFK) the game may cover the chat
with a popup (event, offer, reward), drop to the base or the world map, or
lose the connection. Then the eyes see no chat and she would just wait for
hours. These helpers find the ONE safe thing to press:

  - "Reconnect" on the connection-error dialog;
  - the chat strip at the bottom of the base / world map screen;
  - otherwise a close "X" of a popup: the game draws it as a white
    brush-stroke X (on a dark, red or blue square), found by its shape.

Nothing with a meaning of its own (Buy, Confirm, Attack, Delete...) is ever
pressed; only these three.
"""
from __future__ import annotations

from peva.hands.verify import _norm

import cv2
import numpy as np

CHAT_STRIP = (0.148, 0.961)      # base / world map: the chat preview at the bottom left


def x_buttons(img, min_size: int = 14, max_size: int = 48) -> list[tuple[float, float, int]]:
    """White "X" close marks: (x, y, size), by shape (both diagonals drawn,
    middles of the edges empty)."""
    a = np.asarray(img.convert("RGB"))
    hsv = cv2.cvtColor(a, cv2.COLOR_RGB2HSV)
    m = ((hsv[..., 2] > 205) & (hsv[..., 1] < 60)).astype(np.uint8)
    n, lab, st, cents = cv2.connectedComponentsWithStats(m, 8)
    out = []
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in st[i])
        if not (min_size <= w <= max_size and min_size <= h <= max_size and 0.7 <= w / h <= 1.4):
            continue
        if not (0.15 <= area / float(w * h) <= 0.6):
            continue
        comp = lab[y:y + h, x:x + w] == i
        d1 = d2 = 0
        for t in np.linspace(0.12, 0.88, 15):
            cx, cy, cx2 = int(t * (w - 1)), int(t * (h - 1)), int((1 - t) * (w - 1))
            d1 += bool(comp[max(0, cy - 2):cy + 3, max(0, cx - 2):cx + 3].any())
            d2 += bool(comp[max(0, cy - 2):cy + 3, max(0, cx2 - 2):cx2 + 3].any())
        e = max(1, h // 6)
        edges = [comp[0:e, w // 2 - 1:w // 2 + 2].any(), comp[h - e:h, w // 2 - 1:w // 2 + 2].any(),
                 comp[h // 2 - 1:h // 2 + 2, 0:e].any(), comp[h // 2 - 1:h // 2 + 2, w - e:w].any()]
        if d1 >= 12 and d2 >= 12 and sum(edges) <= 1:
            out.append((float(cents[i][0]), float(cents[i][1]), max(w, h)))
    return out


def popup_close(img) -> tuple[float, float] | None:
    """The close X of a popup: in the upper part of the screen (side icons
    of the base/map lower down look alike), the top-right-most one."""
    H = img.height
    xs = [x for x in x_buttons(img) if x[1] < 0.55 * H]
    if not xs:
        return None
    x, y, _ = max(xs, key=lambda p: p[0] - p[1])
    return x, y


def reconnect_button(words) -> tuple[float, float] | None:
    """"Reconnect" (or "Retry") on a lost-connection dialog: "Connection error", "Network
    ...", "Disconnected", "timed out". Never on a login / account / shop screen."""
    from peva.hands.verify import _norm, find
    keys = [_norm(w.text) for w in words]
    if any(k.startswith(("login", "password", "account", "purchase", "buy", "diamond")) for k in keys):
        return None
    if not any(k.startswith(("connection", "error", "network", "disconnect", "timeout", "timed"))
               for k in keys):
        return None
    for label in ("Reconnect", "Retry"):
        rec = find(words, label)
        if len(rec) == 1:
            return rec[0].cx, rec[0].cy
    return None


def strip_dot(img) -> bool:
    """Red dot at the right end of the base/map chat strip: a new message."""
    from peva.hands.verify import red_dots
    W, H = img.size
    return bool(red_dots(img, (0.86 * W, 0.89 * H, 0.965 * W, H)))


def recovery_step(img, words, scene: str | None, always_chat: bool = False,
                  panel=None) -> tuple[str, tuple[float, float]] | None:
    """What to press now: (what, (x, y)) in image pixels, or None.
    always_chat: open the chat from base / map even without a new message
    (night mode: PEva's place is the chat). panel: the chat panel's x range,
    for the game's own round back arrow on unknown full-panel screens."""
    spot = reconnect_button(words)
    if spot:
        return "Reconnect", spot
    if scene in ("BAZA", "MAPA"):
        # base / map is a fine place to wait; the chat is opened when the strip shows a new message
        if strip_dot(img):
            return "czat na dole ekranu (nowa wiadomość)", (CHAT_STRIP[0] * img.width, CHAT_STRIP[1] * img.height)
        if always_chat:
            return "czat na dole ekranu", (CHAT_STRIP[0] * img.width, CHAT_STRIP[1] * img.height)
        return None
    if chat_visible(words, img.height):
        return None                     # the chat IS there, only not recognised: never press anything
    spot = popup_close(img)
    if spot:
        return "krzyżyk okienka", spot
    if season_screen(words):
        # 17.12 01:55-01:59: left open on Season Buildings, five "I don't know how to get back":
        # it has no X, only the round back arrow bottom-left
        return "strzałka wstecz (Season Buildings)", (SEASON_BACK[0] * img.width, SEASON_BACK[1] * img.height)
    if panel is not None and event_center(words):
        from peva.hands.verify import back_button
        spot = back_button(img, panel)  # Event Center / shop: its round back arrow bottom-left
        if spot:
            return "strzałka wstecz (wydarzenia)", spot
    return None


SEASON_BACK = (0.020, 0.944)
SEASON_KEYS = ("smartgreen", "biolab", "collectresources", "seasonbuildings", "icebloomyield", "seasonglory")


def season_screen(words) -> bool:
    """The Season Buildings window (Smart Greenhouse cards, Bio Lab, Collect Resources)."""
    blob = _norm(" ".join((w.text or "") for w in words))
    return sum(1 for k in SEASON_KEYS if k in blob) >= 2


EVENT_SCREEN = ("furylord", "danger", "lurks", "apocalypse", "chronicles", "tyrant", "preparedness",
                "canyon", "refreshes", "supplies", "weekly", "time-limited")


def event_center(words) -> bool:
    """A full-panel event / shop screen (it has only a back arrow, no X)."""
    seen = {k for w in words for k in EVENT_SCREEN if _norm(w.text).startswith(k)}
    return len(seen) >= 2


def chat_visible(words, H: int) -> bool:
    """The chat's tab bar is readable at the top (Duel / World / Alliance /
    Friend Post / Private Chat): the screen is the chat even if the scene
    pattern did not match (e.g. the window is a few px off its calibrated size)."""
    keys = {"duel", "world", "alliance", "friend", "private"}
    seen = {k for w in words if w.cy < 0.2 * H for k in keys if _norm(w.text).startswith(k)}
    return len(seen) >= 3
