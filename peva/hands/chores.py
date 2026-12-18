"""Small things a player does by the way, besides chatting.

Each chore is: find ONE known thing on a fresh frame -> click it -> check.
Only while autonomy is on and the operator is away, never during a chat
action, rate-limited. Templates are tiny crops of the game's own UI icons.

  alliance help: the orange "handshake" button that floats over any screen
                 when alliance members ask for help (one click helps all).
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

TEMPLATES = Path(__file__).with_name("templates")
HELP_SCORE = 0.6


def _template(name: str):
    img = cv2.imread(str(TEMPLATES / name), cv2.IMREAD_COLOR)
    return img


def help_button(img) -> tuple[float, float] | None:
    """Centre of the alliance-help handshake button, or None."""
    tpl = _template("alliance_help.png")
    if tpl is None:
        return None
    frame = cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR)
    if frame.shape[0] < tpl.shape[0] or frame.shape[1] < tpl.shape[1]:
        return None
    res = cv2.matchTemplate(frame, tpl, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(res)
    if score < HELP_SCORE:
        return None
    h, w = tpl.shape[:2]
    patch = frame[y:y + h, x:x + w]
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    orange = ((hsv[..., 0] >= 10) & (hsv[..., 0] <= 25) & (hsv[..., 1] > 120) & (hsv[..., 2] > 150)).mean()
    if orange < 0.35:                      # the button is an orange square
        return None
    return x + w / 2, y + h / 2
