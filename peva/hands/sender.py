"""PEva's hands: send one ready reply into the game, only while the operator is AFK.

Last Z (Unity) ignores input sent to a background window, so the hands use
the real mouse/keyboard for ~2 seconds - and only when nobody is using the
computer. Order of one send:

  1. autonomy switched on by the operator, reply passed the brain's guards,
     rate limits OK, the computer idle for `idle_seconds`;
  2. the window is still PEva's (Sandboxie box + PID + HWND + exe, re-verified),
     not minimised, and the eyes still show the SAME Private Chat with the SAME
     newest message;
  3. remember the operator's foreground window and cursor;
  4. activate the game, click the chat text box, type, check, press Enter;
     between every step: still the game in front and the cursor where we put
     it - otherwise the operator moved: stop, erase what was typed, give back;
  5. put the cursor and the operator's window back.
"""
from __future__ import annotations

import json
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class HandsConfig:
    idle_seconds: float = 60.0          # no mouse/keyboard this long before PEva may type
    input_box: tuple = (655 / 1280, 684 / 720)   # chat text box, relative to the game's client area
    send_button: tuple = (778 / 1280, 684 / 720)  # green send arrow right of the box (Enter does NOT send)
    min_gap_s: float = 15.0             # between two messages
    max_per_hour: int = 30
    max_age_s: float = 600.0            # a reply older than this is not sent anymore
    before_send_s: float = 1.2          # the game needs a moment to take the typed text before "send"
    after_focus_s: float = 0.6          # after clicking the text box, before typing
    send_tries: int = 3                 # the first click on the arrow may only close the text editing
    send_check_s: float = 0.9           # wait before looking whether the box emptied

    @classmethod
    def load(cls, path: Path = ROOT / "peva_hands.json") -> "HandsConfig":
        c = cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return c
        for k, v in raw.items():
            if hasattr(c, k):
                setattr(c, k, tuple(v) if k in ("input_box", "send_button") else v)
        return c


class Hands:
    def __init__(self, os_layer, verify_binding, screen_check, cfg: HandsConfig | None = None,
                 box_empty=None) -> None:
        self.os = os_layer                      # WinInput or a fake
        self.verify_binding = verify_binding    # () -> (hwnd, (l, t, r, b) client rect) or None
        self.screen_check = screen_check        # (decision) -> (ok, why)
        self.cfg = cfg or HandsConfig.load()
        self.enabled = False                    # the operator's switch in the panel
        self.busy = False
        self.status = "wyłączone"
        self.sent: deque = deque(maxlen=200)    # timestamps
        # () -> True (box shows "Tap to enter text"), False (text still there), None (can't tell)
        self.box_empty = box_empty or (lambda: None)
        # (decision) -> True when something was prepared before typing (Reply quote); never raises
        self.before_type = lambda d: False

    # -- gate ------------------------------------------------------------------
    def can_send(self, decision, now: float) -> tuple[bool, str]:
        if not self.enabled:
            return False, "samodzielne odpowiadanie wyłączone"
        if decision is None or decision.status != "ready" or getattr(decision, "sent", False):
            return False, "brak odpowiedzi do wysłania"
        if now - decision.at > self.cfg.max_age_s:
            return False, "odpowiedź za stara — nie wysyłam"
        if self.sent and now - self.sent[-1] < self.cfg.min_gap_s:
            return False, "odstęp między wiadomościami"
        if sum(1 for t in self.sent if now - t < 3600) >= self.cfg.max_per_hour:
            return False, f"limit {self.cfg.max_per_hour} wiadomości na godzinę"
        idle = self.os.idle_seconds()
        if idle < self.cfg.idle_seconds:
            return False, f"czekam, aż będziesz AFK ({idle:.0f}/{self.cfg.idle_seconds:.0f} s)"
        return True, ""

    # -- one send ----------------------------------------------------------------
    def send(self, decision, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        ok, why = self.can_send(decision, now)
        if not ok:
            self.status = why
            return False
        bound = self.verify_binding()
        if bound is None:
            self.status = "okno PEvy niezweryfikowane — nie piszę"
            return False
        hwnd, (l, t, r, b) = bound
        if self.os.is_minimized(hwnd):
            self.status = "gra zminimalizowana — nie piszę"
            return False
        ok, why = self.screen_check(decision)
        if not ok:
            self.status = why
            return False

        self.busy = True
        prev_fg, prev_cursor = self.os.foreground(), self.os.cursor()
        target = (round(l + self.cfg.input_box[0] * (r - l)), round(t + self.cfg.input_box[1] * (b - t)))
        send_at = (round(l + self.cfg.send_button[0] * (r - l)), round(t + self.cfg.send_button[1] * (b - t)))
        typed = 0
        done = False

        moved = {"by_user": False}

        def touched_by_user() -> bool:
            return moved["by_user"]

        def near(a, b) -> bool:
            return a is not None and b is not None and abs(a[0] - b[0]) <= 3 and abs(a[1] - b[1]) <= 3

        def operator_away() -> bool:
            try:
                return self.os.idle_seconds() >= self.cfg.idle_seconds
            except Exception:  # noqa: BLE001
                return False

        def still_ours() -> bool:
            if self.os.foreground() == hwnd and near(self.os.cursor(), target):
                return True
            if self.os.foreground() == hwnd and operator_away():
                # the operator didn't touch anything (Windows' own idle timer says so):
                # the cursor was moved by the game/system - put it back once
                self.os.move(*target)
                time.sleep(0.05)
                if near(self.os.cursor(), target):
                    return True
            if not near(self.os.cursor(), target) and not near(self.os.cursor(), prev_cursor) \
                    and not operator_away():
                moved["by_user"] = True
            return False

        def where() -> str:
            c = self.os.cursor()
            return f" (kursor {c}, cel {target}, okno {'gra' if self.os.foreground() == hwnd else 'inne'})"

        try:
            if not self.os.activate(hwnd):
                self.status = "nie udało się aktywować okna gry"
                return False
            if self.verify_binding() is None:           # same window after activation?
                self.status = "okno zmieniło się — przerwane"
                return False
            replying = bool(self.before_type(decision))  # e.g. Reply quote attached
            self.os.move(*target)
            time.sleep(0.05)
            if not still_ours():
                self.status = ("ruszyłeś myszą — przerwane" if moved["by_user"] else
                               "kursor nie trafia w pole tekstu — przerwane") + where()
                return False
            self.os.click()
            time.sleep(self.cfg.after_focus_s)
            if not replying:                            # Backspace could drop the Reply quote
                self.os.clear_field()                   # leftovers from an earlier try
            time.sleep(0.1)

            def check() -> bool:
                nonlocal typed
                if not still_ours():
                    return False
                typed += 1
                return True

            emoji = any(ord(c) > 0xFFFF for c in decision.reply)
            if emoji and hasattr(self.os, "paste_text"):
                ok_typed = self.os.paste_text(decision.reply, check)     # emoji survive only a paste
            else:
                ok_typed = self.os.type_text(decision.reply, check)
            if not ok_typed:
                self.status = "ruszyłeś myszą albo zmieniło się okno — przerwane, tekst usunięty" + where()
                return False
            time.sleep(self.cfg.before_send_s)
            if not still_ours():
                self.status = "przerwane przed wysłaniem — tekst usunięty"
                return False
            # Last Z sends with the green arrow button, not with Enter
            self.os.move(*send_at)
            time.sleep(0.3)
            if self.os.foreground() != hwnd or not near(self.os.cursor(), send_at):
                moved["by_user"] = not near(self.os.cursor(), send_at) and not operator_away()
                self.status = "przerwane przed wysłaniem — tekst usunięty" + where()
                return False
            self.os.click()
            # Unity: the first click outside a focused text field often only
            # ends the editing. Look: text still in the box -> click again.
            # Never click blindly: an empty box turns the arrow into "+".
            for _ in range(max(0, self.cfg.send_tries - 1)):
                time.sleep(self.cfg.send_check_s)
                if self.box_empty() is not False:
                    break
                if self.os.foreground() != hwnd or not near(self.os.cursor(), send_at):
                    moved["by_user"] = not near(self.os.cursor(), send_at) and not operator_away()
                    self.status = "przerwane przed wysłaniem — tekst usunięty"
                    return False
                self.os.click()
            if self.box_empty() is False:
                self.status = "nie udało się kliknąć „wyślij” — tekst usunięty"
                return False
            done = True
            typed = 0
            decision.sent = True
            decision.sent_at = time.time()
            self.sent.append(now)
            self.status = f"wysłano do {decision.partner} — czekam na potwierdzenie na ekranie"
            return True
        finally:
            if typed and self.os.foreground() == hwnd:
                if self.os.cursor() != target and not touched_by_user():
                    self.os.move(*target)
                    self.os.click()
                self.os.clear_field()                   # never leave a half message in the box
            if not touched_by_user():
                # we still own the mouse: give the cursor and the window back
                self.os.move(*prev_cursor)
                if prev_fg and prev_fg != hwnd:
                    self.os.activate(prev_fg)
            # else: the operator took over - don't yank the mouse or windows away
            self.busy = False
            if not done and decision is not None:
                decision.send_attempts = getattr(decision, "send_attempts", 0) + 1
