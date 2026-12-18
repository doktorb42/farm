"""farmLastZ panel (python main.py).

Left: the day plan (every task, the game's own counters, what is left).
Right: the settings (which tasks, squads, resources, shield, SvS).
Top: what the bot sees and does now, and the one big switch.

The bot plays like a person who logs in: at start and at every new game day
(03:00 Polish time) it does everything that is open, one task after another,
then comes back to each task on its own schedule. It moves the mouse only when
you have not touched the mouse/keyboard for a while; moving the mouse stops it.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from farm import plan
from farm.i18n import tr
from farm.runner import Runner, Schedule, recorded_due
from farm.settings import RESOURCES, Settings
from peva.config import Config
from peva.eyes.state import EyeState
from peva.hands.routines import Routines
from peva.hands.verify import Verifier
from peva.ui import PlayerWindow

ROOT = Path(__file__).resolve().parent.parent

BG, CARD, CARD2, LINE = "#14161b", "#1d2129", "#252a34", "#2e3440"
TEXT, MUTED, ACCENT = "#e7e9ef", "#98a1b3", "#3ecf8e"
OK, WARN, BAD, OFF = "#3ecf8e", "#f5a524", "#ef5350", "#5b6372"
FONT = "Segoe UI"

HELP_EVERY_S = 120.0          # alliance help button
PRE_RESET_MIN = 45                     # this long before the game's reset: the last round
PRE_RESET_TASKS = ("events", "bounty", "trucks", "techs", "gifts", "mail", "radar", "heal", "gather")
FIGHT_TASKS = ("trucks", "bounty", "events", "chopper")   # tasks that open battle screens of our own
RECOVER_GAPS_S = (5, 10, 20, 40, 60)   # back-to-base tries one after another: ever longer gaps
RECONNECT_LOOK_S = 10.0       # off the base/map this long: a look for the "Reconnect" dialog
RECOVER_AFTER_S = 60.0        # not on the base/map this long -> back to the base
RECOVERS_PER_HOUR = 30
SHIELD_S = 8 * 3600.0
TOP_TASKS = ("shield", "busterday", "shield_test", "chopper_end")   # never stopped for another
TICKER_EVERY_S = 30
SQUADS_EVERY_S = 20
SHIELDS_LOW = 2                # 8h shields in the warehouse at or below this: the panel warns
CHOPPER_FOCUS_S = 15 * 60        # after a chopper is seen: its chat looked at ...
CHOPPER_FOCUS_EVERY_S = 120      # ... this often (other tasks still run in between)
DOTS_EVERY_S = 120             # the red badges on the right icons: a look this often
DOT_AGAIN_S = 2 * 3600         # one icon's badge makes its task due at most this often (mail stays red)
NURSE_EVERY_S = 20                    # the nurse icon (a heal done): a look every 20 s                   # the "zz" of a squad back home: a look every 20 s.0         # the chat line at the bottom: "Explore Treasure" looked for
SHIELD_IDLE_S = 1.0           # an attack: the bot takes the mouse after this long without yours
TINT_EVERY_S = 1.0            # the attack warning looked for this often


class Interrupted(BaseException):
    """An attack: the running task stops at its next move (a BaseException, so no
    `except Exception` in a task can swallow it)."""


class AbortableOS:
    """The hands for an ordinary task: every move, click, key and wheel first asks whether
    the shield needs the hands (operator 09.12: the shield is top 1). Letting go of a
    pressed button and reading the screen/cursor are never stopped."""

    STOPPABLE = {"move", "click", "press", "type_text", "paste_text", "enter", "wheel", "escape",
                 "clear_field", "backspace"}

    def __init__(self, os_layer, flag: threading.Event) -> None:
        self._os = os_layer
        self._flag = flag

    def __getattr__(self, name):
        attr = getattr(self._os, name)
        if name in self.STOPPABLE and callable(attr):
            def guarded(*a, **k):
                if self._flag.is_set():
                    raise Interrupted()
                return attr(*a, **k)
            return guarded
        return attr

EYE_TEXT = {
    EyeState.READY: ("Widzi grę", OK),
    EyeState.PAUSED: ("Wstrzymane", OFF),
    EyeState.MINIMIZED: ("Okno gry zminimalizowane", WARN),
    EyeState.STALE: ("Obraz się nie zmienia", WARN),
    EyeState.NO_WINDOW: ("Nie widzę gry (sandbox PEva)", BAD),
    EyeState.AMBIGUOUS: ("Kilka okien — nie wiem które", BAD),
    EyeState.SANDBOX_ERROR: ("Problem z Sandboxie", BAD),
    EyeState.CAPTURE_FAILED: ("Przechwyt nie działa", BAD),
    EyeState.WRONG_SIZE: ("Zły rozmiar okna gry", WARN),
    EyeState.CALIBRATION_REQUIRED: ("Wymaga kalibracji", WARN),
    EyeState.UNRECOGNIZED: ("Inny ekran", WARN),
}

STATUS = {"gifts": "odbieram prezenty sojuszu…", "mail": "odbieram pocztę…",
          "gather": "wysyłam oddziały na zbieranie…", "events": "eventy: rajdy / Furylord / nagrody / sklepy…",
          "techs": "datki na technologie (Zent)…", "trucks": "trucki: plądrowanie i własne…",
          "bounty": "bounty: pomoc, misje, plądrowanie…", "heal": "leczenie wojsk (Heal do 1 h)…",
          "radar": "radar: Claim All…", "chopper": "chopper sojuszu: czat Alliance, Explore Treasure…"}


MARK_TEXT = {                 # plan mark -> (what the table says, colour tag): only the sign,
    plan.DONE: ("✔", "done"),  # the colour says the rest -- room for "Last" on a small screen (15.12)
    plan.TODO: ("●", "todo"),
    plan.AGAIN: ("↻", "again"),
    plan.OFF: ("–", "off"),
}


def fit(text: str, px: int, measure) -> str:
    """Cut text to what really fits px pixels (measure = font.measure), "…" at the end.
    Operator 15.12: a fixed 34 characters still cut notes on a big screen -- now the
    column's real width decides, and the mouse over a row shows everything."""
    if px <= 0 or measure(text) <= px:
        return text
    lo, hi = 0, len(text)
    while lo < hi:                                  # longest start that fits with the "…"
        mid = (lo + hi + 1) // 2
        if measure(text[:mid].rstrip() + "…") <= px:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + "…"


def short_note(note: str) -> str:
    """ "sprawdzone 12:40 — zbieranie: wysłano 2 | ..." -> "12:40 · gathering: sent 2" in the
    panel's language, only the result's first part, cut to fit (operator 15.12: the notes
    stayed Polish -- they were cut mid-word before the translation could match them)."""
    from farm.i18n import tr
    note = note.replace("jeszcze nie sprawdzone", "—").replace("wyłączone w ustawieniach", "")
    when = ""
    if note.startswith("sprawdzone "):
        when, _, note = note[len("sprawdzone "):].partition(" — ")
    note = note.split(" | ")[0].split("; ")[0].strip()      # the summary only, not every detail
    if note.startswith("darmowe nagrody:"):                  # "free rewards: Idle Reward, shields..., stock..."
        note = note.split(", ")[0]
    note = tr(note) if note else note
    return f"{when} · {note}" if when and note else (when or note)


def full_note(note: str) -> str:
    """The tip under the mouse: the whole note, every detail, in the panel's language.
    Operator 15.12: tr() of the whole "sprawdzone 20:42 — ..." stayed Polish -- the time in
    front stops the match, so the time goes apart and each " | " part is translated alone."""
    from farm.i18n import tr
    note = note.replace("jeszcze nie sprawdzone", "—").replace("wyłączone w ustawieniach", "")
    when = ""
    if note.startswith("sprawdzone "):
        when, _, note = note[len("sprawdzone "):].partition(" — ")
    parts = [tr(x.strip()) for x in note.split(" | ") if x.strip()]
    text = "\n".join(parts)
    return f"{when} · {text}" if when and text else (when or text)


class FarmRoutines(Routines):
    """No chat on a farm account: every task ends on the base, not in the chat."""

    def back_to_chat(self) -> bool:
        return self.to_base()


class Card(tk.Frame):
    def __init__(self, master, title: str):
        super().__init__(master, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        tk.Label(self, text=title.upper(), bg=CARD, fg=MUTED, font=(FONT, 8, "bold")).pack(
            anchor="w", padx=12, pady=(10, 0))
        self.value = tk.Label(self, text="—", bg=CARD, fg=TEXT, font=(FONT, 12, "bold"), anchor="w")
        self.value.pack(anchor="w", padx=12)
        self.detail = tk.Label(self, text="", bg=CARD, fg=MUTED, font=(FONT, 9), anchor="w",
                               justify="left", wraplength=260)
        self.detail.pack(anchor="w", padx=12, pady=(0, 10), fill="x")

    def set(self, value: str, detail: str = "", color: str = TEXT) -> None:
        self.value.configure(text=value, fg=color)
        self.detail.configure(text=detail)


class FarmPanel:
    def __init__(self, config: Config, dpi_mode: str = "?") -> None:
        self.root = tk.Tk()
        self.root.title("farmLastZ")
        self.root.configure(bg=BG)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"{min(1060, sw - 80)}x{min(700, sh - 120)}+40+30")
        self.root.minsize(860, 560)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.closed = False
        self.restart = False                 # the language switch: main.py builds the panel again

        self.settings = Settings(ROOT)
        self.settings.sync_rules()
        from farm import i18n
        i18n.install(self.settings["lang"])      # English: put on every text shown from here on
        box = str(self.settings["sandbox"] or "").strip()
        if box and box != config.sandbox_name:
            import dataclasses
            config = dataclasses.replace(config, sandbox_name=box)
        self.box = config.sandbox_name
        # PEva (the first farm) keeps its old file names; another box gets its own
        self.tag = "" if self.box == "PEva" else "_" + re.sub(r"[^A-Za-z0-9_-]", "_", self.box)
        from peva.hands.events import EventState
        self.state = EventState(ROOT / f"farm_state{self.tag}.json")
        from farm import gpu_ocr
        gpu_ocr.ENABLED["on"] = bool(self.settings["gpu_ocr"])
        if gpu_ocr.ENABLED["on"]:
            gpu_ocr.warm_up()                   # the models load in the background

        # the eyes: the verified game window of that sandbox (hidden diagnostics window does the work)
        self.eyes = PlayerWindow(config, dpi_mode=dpi_mode, master=self.root)
        self.eyes.root.withdraw()
        self.os = None
        if os.name == "nt":
            from peva.hands.win_input import WinInput
            self.os = WinInput()
        self.busy = False
        self.status = "czekam"
        self.schedule = Schedule()
        self.runner = Runner(ROOT, self.state, self.settings, self._routines)
        self.runner.schedule = self.schedule
        from peva.hands.shield import AttackWatch
        self.attack = AttackWatch()
        self.last_tint = 0.0
        self.last_ticker = 0.0
        self.last_ticker_line = ""
        self.last_reconnect_look = 0.0
        self.last_squads = 0.0
        self.last_dots = 0.0
        self.dot_fired: dict = {}
        self.last_nurse = 0.0
        self.abort = threading.Event()        # set = the running task stops: the shield goes first
        self.abort_why = "tarcza"             # who stopped it (14.12 21:28: the chopper, logged as an attack)
        self.current = None                   # the name of the running task
        self.buster_try = 0.0
        self.buster_checked = 0.0
        self.last_help = 0.0
        self.helps = 0
        self.last_base_seen = time.time()
        self.last_recover = 0.0
        self.recover_times: list[float] = []
        self.last_stuck_shot = 0.0
        self.last_logged = ""
        self.shape_bad_since = None
        self.shape_fix_at = -1e9
        self.recorder = None
        self._build()
        self._tick_id = self.root.after(500, self.tick)
        threading.Thread(target=self._game_update_check, daemon=True).start()

    def _game_update_check(self) -> None:
        """At start: did the game's data bundles change since the last full check?
        (names / sizes only; the full comparison is tools\\game_update_check.py)."""
        from farm import gameversion
        try:
            diff = gameversion.changed()
        except Exception:  # noqa: BLE001 -- a look at file names must never stop the panel
            return
        if diff:
            self.note("gra zaktualizowana — dane gry się zmieniły (" + "; ".join(diff[:3]) +
                      ") — uruchom tools\\game_update_check.py")

    # -- layout -----------------------------------------------------------------
    def _build(self) -> None:
        top = tk.Frame(self.root, bg=BG)
        top.pack(fill="x", padx=18, pady=(14, 6))
        tk.Label(top, text="farmLastZ", bg=BG, fg=TEXT, font=(FONT, 20, "bold")).pack(side="left")
        self.day_label = tk.Label(top, text="", bg=BG, fg=MUTED, font=(FONT, 10))
        self.day_label.pack(side="left", padx=12, pady=(8, 0))
        self.switch = tk.Button(top, text="", command=self.toggle_bot, relief="flat", bd=0, padx=18, pady=8,
                                font=(FONT, 10, "bold"), cursor="hand2")
        self.switch.pack(side="right")
        en = str(self.settings["lang"]).startswith("en")
        tk.Button(top, text="Polski" if en else "English", command=self.toggle_lang, relief="flat", bd=0,
                  padx=12, pady=8, bg=CARD2, fg=TEXT, activebackground=LINE, activeforeground=TEXT,
                  font=(FONT, 9, "bold"), cursor="hand2").pack(side="right", padx=8)

        cards = tk.Frame(self.root, bg=BG)
        cards.pack(fill="x", padx=18, pady=4)
        self.card_eyes = Card(cards, "Oczy")
        self.card_now = Card(cards, "Teraz")
        self.card_shield = Card(cards, "Tarcza")
        for i, c in enumerate((self.card_eyes, self.card_now, self.card_shield)):
            c.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            cards.columnconfigure(i, weight=1, uniform="c")

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True, padx=18, pady=8)
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2, minsize=400)
        body.rowconfigure(0, weight=1)

        # the day plan
        left = tk.Frame(body, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        head = tk.Frame(left, bg=CARD)
        head.pack(fill="x", padx=12, pady=(10, 6))
        tk.Label(head, text="PLAN DNIA", bg=CARD, fg=TEXT, font=(FONT, 11, "bold")).pack(side="left")
        self.plan_sum = tk.Label(head, text="", bg=CARD, fg=TEXT, font=(FONT, 10, "bold"))
        self.plan_sum.pack(side="right")
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("Plan.Horizontal.TProgressbar", troughcolor=CARD2, background=OK, bordercolor=CARD,
                        lightcolor=OK, darkcolor=OK, thickness=8)
        self.progress = ttk.Progressbar(head, style="Plan.Horizontal.TProgressbar", length=160, maximum=100)
        self.progress.pack(side="right", padx=10)
        style.configure("Plan.Treeview", background=CARD, fieldbackground=CARD, foreground=TEXT,
                        rowheight=27, borderwidth=0, relief="flat", font=(FONT, 10))
        style.configure("Plan.Treeview.Heading", background=CARD, foreground=MUTED, relief="flat",
                        borderwidth=0, font=(FONT, 9, "bold"))
        style.map("Plan.Treeview.Heading", background=[("active", CARD)])
        style.layout("Plan.Treeview", [("Plan.Treeview.treearea", {"sticky": "nswe"})])   # no frame
        tframe = tk.Frame(left, bg=CARD)
        tframe.pack(fill="both", expand=True, padx=(10, 4), pady=(0, 8))
        self.tree = ttk.Treeview(tframe, columns=("mark", "what", "count", "note"), show="headings",
                                 style="Plan.Treeview", selectmode="none")
        for col, title, w, anchor in (("mark", "", 30, "center"), ("what", "Zadanie", 215, "w"),
                                      ("count", "Licznik", 80, "center"), ("note", "Ostatnio", 250, "w")):
            self.tree.heading(col, text=title, anchor=anchor)
            self.tree.column(col, width=w, minwidth=30 if col == "mark" else 60, anchor=anchor,
                             stretch=col == "note")       # the window's extra room goes to "Last"
        self.tree.tag_configure("group", background=BG, foreground=MUTED, font=(FONT, 9, "bold"))
        self.tree.tag_configure("done", foreground=OK)
        self.tree.tag_configure("todo", foreground=TEXT)           # the status column says it; calm rows
        self.tree.tag_configure("again", foreground="#9cc4ff")
        self.tree.tag_configure("off", foreground=OFF)
        self.tree.tag_configure("odd", background=CARD)
        self.tree.tag_configure("even", background="#20252e")
        style.configure("Plan.Vertical.TScrollbar", background=CARD2, troughcolor=CARD, bordercolor=CARD,
                        arrowcolor=MUTED, lightcolor=CARD2, darkcolor=CARD2, gripcount=0)
        bar = ttk.Scrollbar(tframe, orient="vertical", command=self.tree.yview, style="Plan.Vertical.TScrollbar")
        self.tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        from tkinter import font as tkfont
        self._tree_font = tkfont.Font(family=FONT, size=10)
        self._plan_full: dict[str, tuple] = {}         # row id -> the whole texts (for the fit and the tip)
        self.tree.bind("<Configure>", lambda _e: self._refit_later())
        self.tree.bind("<Motion>", self._plan_tip)
        self.tree.bind("<Leave>", lambda _e: self._plan_tip_hide())
        btns = tk.Frame(left, bg=CARD)
        btns.pack(fill="x", padx=12, pady=(0, 6))
        self._button(btns, "Zrób teraz wszystko, co otwarte", self.do_all_now).pack(side="left")
        self._button(btns, "Dziennik dnia", self.show_log).pack(side="left", padx=8)
        self._button(btns, "Raporty dni", self.open_reports).pack(side="left")

        tk.Label(left, text="ZADANIA Z NAGRAŃ  ·  bot powtarza Twoje kliknięcia", bg=CARD, fg=MUTED,
                 font=(FONT, 9, "bold")).pack(anchor="w", padx=12, pady=(6, 2))
        recf = tk.Frame(left, bg=CARD)
        recf.pack(fill="x", padx=12, pady=(0, 10))
        self.rec_list = tk.Listbox(recf, bg=CARD2, fg=TEXT, relief="flat", highlightthickness=0, height=2,
                                   selectbackground=ACCENT, selectforeground="#0b0d10", font=(FONT, 10),
                                   activestyle="none")
        self.rec_list.pack(fill="x")
        rb = tk.Frame(recf, bg=CARD)
        rb.pack(fill="x", pady=(4, 0))
        for text, cmd in (("Dodaj nagranie…", self.add_recorded), ("Włącz / wyłącz", self.toggle_recorded),
                          ("Zrób teraz", self.run_recorded_now), ("Usuń", self.remove_recorded)):
            self._button(rb, text, cmd).pack(side="left", padx=(0, 6))
        self._refresh_recorded()

        # settings
        # (a scrolling column: with the places list it is taller than the window -- 09.12)
        outer = tk.Frame(body, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        outer.grid(row=0, column=1, sticky="nsew")
        canvas = tk.Canvas(outer, bg=CARD, highlightthickness=0, bd=0)
        sbar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview, style="Plan.Vertical.TScrollbar")
        right = tk.Frame(canvas, bg=CARD)
        inner = canvas.create_window((0, 0), window=right, anchor="nw")
        right.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(inner, width=e.width))
        canvas.configure(yscrollcommand=sbar.set)
        sbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        def wheel(e):
            canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")
        outer.bind("<Enter>", lambda _e: canvas.bind_all("<MouseWheel>", wheel))
        outer.bind("<Leave>", lambda _e: canvas.unbind_all("<MouseWheel>"))
        tk.Label(right, text="USTAWIENIA", bg=CARD, fg=MUTED, font=(FONT, 8, "bold")).pack(
            anchor="w", padx=12, pady=(10, 4))
        s = self.settings
        self.task_vars = {}
        grid = tk.Frame(right, bg=CARD)
        grid.pack(fill="x", padx=12)
        for i, (key, label) in enumerate((("events", "Eventy, sklepy, VIP"), ("bounty", "Bounty"),
                                          ("trucks", "Trucki"), ("gather", "Zbieranie"),
                                          ("heal", "Leczenie wojsk"), ("radar", "Radar"),
                                          ("freebies", "Darmowe nagrody"), ("train", "Szkolenie wojsk"),
                                          ("chopper", "Chopper sojuszu"),
                                          ("gifts", "Prezenty sojuszu"), ("mail", "Poczta"),
                                          ("techs", "Datki (Zent)"), ("help", "Pomoc sojusznikom"))):
            v = tk.BooleanVar(value=s.task_on(key))
            self.task_vars[key] = v
            self._check(grid, label, v, lambda k=key, var=v: s.set_task(k, var.get())).grid(
                row=i // 2, column=i % 2, sticky="w", pady=1)

        self._section(right, "Konto farmy")
        row = tk.Frame(right, bg=CARD)
        row.pack(fill="x", padx=12, pady=(2, 0))
        tk.Label(row, text="Piaskownica Sandboxie:", bg=CARD, fg=TEXT, font=(FONT, 9)).pack(side="left")
        tk.Label(row, text=self.box, bg=CARD, fg=OK, font=(FONT, 9, "bold")).pack(side="left", padx=6)
        self._button(row, "Zmień konto…", self.change_box).pack(side="right")

        self._section(right, "Zbieranie")
        row = tk.Frame(right, bg=CARD)
        row.pack(fill="x", padx=12)
        tk.Label(row, text="Oddziały:", bg=CARD, fg=TEXT, font=(FONT, 9)).pack(side="left")
        self.squad_vars = {}
        for n in (1, 2, 3):
            v = tk.BooleanVar(value=n in s["gather_squads"])
            self.squad_vars[n] = v
            self._check(row, str(n), v, self._save_squads).pack(side="left")
        v1 = tk.BooleanVar(value=bool(s["squad1_after_events"]))
        self._check(right, "Oddział 1 zbiera dopiero po rajdach i Furylordzie", v1,
                    lambda: s.set("squad1_after_events", v1.get())).pack(anchor="w", padx=12)
        row = tk.Frame(right, bg=CARD)
        row.pack(fill="x", padx=12)
        tk.Label(row, text="Surowce:", bg=CARD, fg=TEXT, font=(FONT, 9)).pack(side="left")
        self.kind_vars = {}
        for k, label in RESOURCES.items():
            v = tk.BooleanVar(value=k in s["gather_kinds"])
            self.kind_vars[k] = v
            self._check(row, label, v, self._save_kinds).pack(side="left")
        vs = tk.BooleanVar(value=bool(s["gather_smart"]))
        self._check(right, "Najpierw surowiec, którego mam najmniej", vs,
                    lambda: s.set("gather_smart", vs.get())).pack(anchor="w", padx=12)

        self._section(right, "Saga, skrzynie, mur")
        for key, label in (("saga_on", "Survival Saga: oddział 1 atakuje zombie z Sagi"),
                           ("chests_on", "Main łupi: otwieraj skrzynie food/wood (nie złote)"),
                           ("walls_on", "Naprawa muru < 30% (max 200 diamentów/dzień)"),
                           ("season_on", "Sezon: odczyt budynków sezonu i odbiór Icebloom"),
                           ("season_upgrade_on", "Sezon: ulepszaj Bio Lab / Greenhouse wg planu (bez diamentów)"),
                           ("hunt_on", "Sezon: oddział 1 poluje na Snow Leopardy (Frost Core, 30/dzień)")):
            vx = tk.BooleanVar(value=bool(s[key]))
            self._check(right, label, vx, lambda k=key, var=vx: s.set(k, var.get())).pack(anchor="w", padx=12)

        self._section(right, "Odczyt ekranu")
        vg = tk.BooleanVar(value=bool(s["gpu_ocr"]))
        self._check(right, "OCR na karcie graficznej (gdy Windows nie odczyta)", vg,
                    lambda: self._set_gpu_ocr(vg.get())).pack(anchor="w", padx=12)
        self.gpu_label = tk.Label(right, text="", bg=CARD, fg=MUTED, font=(FONT, 9), anchor="w")
        self.gpu_label.pack(anchor="w", padx=12)
        self._show_gpu_state()

        self._section(right, "Tarcza 8h")
        vb = tk.BooleanVar(value=bool(s["shield_busterday"]))
        self._check(right, "Sobota (busterday): cały dzień od resetu", vb,
                    lambda: s.set("shield_busterday", vb.get())).pack(anchor="w", padx=12)
        va = tk.BooleanVar(value=bool(s["shield_on_attack"]))
        self._check(right, "Gdy ktoś atakuje bazę (czerwony ekran)", va,
                    lambda: s.set("shield_on_attack", va.get())).pack(anchor="w", padx=12)
        row = tk.Frame(right, bg=CARD)
        row.pack(fill="x", padx=12, pady=(2, 0))
        self._button(row, "Main łupi — bez tarczy 1 h", self.main_plunders).pack(side="left")
        row2 = tk.Frame(right, bg=CARD)
        row2.pack(fill="x", padx=12, pady=(4, 0))
        self._button(row2, "Tarczy nie ma — zeruj licznik", self.shield_gone).pack(side="left")
        self.pause_label = tk.Label(row, text="", bg=CARD, fg=WARN, font=(FONT, 9))
        self.pause_label.pack(side="left", padx=8)

        self._section(right, "Plądrowanie")
        vl = tk.BooleanVar(value=bool(s["bounty_plunder_live"]))
        self._check(right, "Bounty: naprawdę plądruj (wyłączone = tylko próba)", vl,
                    lambda: s.set("bounty_plunder_live", vl.get())).pack(anchor="w", padx=12)
        row = tk.Frame(right, bg=CARD)
        row.pack(fill="x", padx=12, pady=(2, 0))
        tk.Label(row, text="SvS — wróg:", bg=CARD, fg=TEXT, font=(FONT, 9)).pack(side="left")
        self._button(row, "Zmień…", self.set_svs).pack(side="right")
        self.svs_label = tk.Label(row, text="", bg=CARD, fg=MUTED, font=(FONT, 9), anchor="w")
        self.svs_label.pack(side="left", padx=6, fill="x", expand=True)
        tk.Label(right, text="Stanu 772 bot nigdy nie plądruje.", bg=CARD, fg=MUTED, font=(FONT, 8)).pack(
            anchor="w", padx=12)
        tk.Label(right, text="Miejsca bounty (współrzędne — bot wpisuje je w grze):", bg=CARD, fg=TEXT,
                 font=(FONT, 9)).pack(anchor="w", padx=12, pady=(6, 0))
        self.place_list = tk.Listbox(right, bg=CARD2, fg=TEXT, relief="flat", highlightthickness=0, height=4,
                                     selectbackground=ACCENT, selectforeground="#0b0d10", font=(FONT, 9),
                                     activestyle="none")
        self.place_list.pack(fill="x", padx=12, pady=(2, 0))
        self.place_list.bind("<Double-Button-1>", lambda _e: self.edit_place())
        pb = tk.Frame(right, bg=CARD)
        pb.pack(fill="x", padx=12, pady=(4, 0))
        self._button(right, "Wklej skopiowane z gry", self.paste_places).pack(anchor="w", padx=12, pady=(4, 0))
        for text, cmd in (("Dodaj…", self.add_place), ("Edytuj…", self.edit_place),
                          ("Wł./wył.", self.toggle_place), ("Usuń", self.remove_place)):
            self._button(pb, text, cmd).pack(side="left", padx=(0, 4))
        self._refresh_places()

        self._section(right, "Ręce")
        row = tk.Frame(right, bg=CARD)
        row.pack(fill="x", padx=12)
        tk.Label(row, text="Rusza myszą po", bg=CARD, fg=TEXT, font=(FONT, 9)).pack(side="left")
        self.idle_var = tk.IntVar(value=int(s["idle_seconds"]))
        sp = tk.Spinbox(row, from_=5, to=600, width=5, textvariable=self.idle_var, command=self._save_idle,
                        bg=CARD2, fg=TEXT, relief="flat", buttonbackground=CARD2)
        sp.bind("<FocusOut>", lambda _e: self._save_idle())
        sp.pack(side="left", padx=6)
        tk.Label(row, text="s bez Twojej myszki", bg=CARD, fg=TEXT, font=(FONT, 9)).pack(side="left")

        vj = tk.BooleanVar(value=bool(s["chopper_join"]))
        self._check(right, "Chopper: wysyłaj wolny oddział (bez tego tylko klikanie na końcu)", vj,
                    lambda: s.set("chopper_join", vj.get())).pack(anchor="w", padx=12)
        vr = tk.BooleanVar(value=bool(s["radar_hold"]))
        self._check(right, "Radar: w czwartek i niedzielę nie odbiera (na pt/pn)", vr,
                    lambda: s.set("radar_hold", vr.get())).pack(anchor="w", padx=12)

        self._section(right, "Szkolenie wojsk")
        row = tk.Frame(right, bg=CARD)
        row.pack(fill="x", padx=12)
        tk.Label(row, text="Szkoli do", bg=CARD, fg=TEXT, font=(FONT, 9)).pack(side="left")
        self.train_var = tk.IntVar(value=int(s["train_limit"]))
        sp = tk.Spinbox(row, from_=0, to=200000, increment=500, width=7, textvariable=self.train_var,
                        command=self._save_train, bg=CARD2, fg=TEXT, relief="flat", buttonbackground=CARD2)
        sp.bind("<FocusOut>", lambda _e: self._save_train())
        sp.pack(side="left", padx=6)
        tk.Label(row, text="wojsk (reszta miejsca na piątek)", bg=CARD, fg=TEXT, font=(FONT, 9)).pack(side="left")
        vf = tk.BooleanVar(value=bool(s["train_friday_full"]))
        self._check(right, "W piątek (gra) szkoli do pełna — punkty", vf,
                    lambda: s.set("train_friday_full", vf.get())).pack(anchor="w", padx=12)

        self._section(right, "Zasoby")
        row = tk.Frame(right, bg=CARD)
        row.pack(fill="x", padx=12)
        tk.Label(row, text="Nie szkoli i nie leczy poniżej", bg=CARD, fg=TEXT, font=(FONT, 9)).pack(side="left")
        self.reserve_var = tk.IntVar(value=int(s["spend_reserve_m"]))
        sp = tk.Spinbox(row, from_=0, to=5000, increment=10, width=5, textvariable=self.reserve_var,
                        command=self._save_reserve, bg=CARD2, fg=TEXT, relief="flat", buttonbackground=CARD2)
        sp.bind("<FocusOut>", lambda _e: self._save_reserve())
        sp.pack(side="left", padx=6)
        tk.Label(row, text="M (0 = bez limitu)", bg=CARD, fg=TEXT, font=(FONT, 9)).pack(side="left")
        self.rss_label = tk.Label(right, text="", bg=CARD, fg=MUTED, font=(FONT, 9), justify="left",
                                  wraplength=420, anchor="w")
        self.rss_label.pack(fill="x", padx=12)
        self._button(right, "Wykres zasobów (7 dni)", self.show_resources).pack(anchor="w", padx=12, pady=(4, 0))

        foot = tk.Frame(right, bg=CARD)
        foot.pack(fill="x", padx=12, pady=10)
        more = tk.Menubutton(foot, text="Więcej ▾", bg=CARD2, fg=TEXT, activebackground=LINE,
                             activeforeground=TEXT, relief="flat", padx=12, pady=6, font=(FONT, 9, "bold"))
        menu = tk.Menu(more, tearoff=False, bg=CARD2, fg=TEXT, activebackground=ACCENT)
        menu.add_command(label="Oczy: podgląd i kalibracja", command=self.eyes.show)
        menu.add_command(label="Konto farmy: zmień piaskownicę…", command=self.change_box)
        menu.add_command(label="Nagrywanie: pokaż botowi, jak to robisz", command=self.toggle_recording)
        menu.add_command(label="Tarcza: sprawdź (test — bez „Use”)", command=self.test_shield)
        menu.add_command(label="Otwórz folder diagnostyki", command=self.open_diagnostics)
        more.configure(menu=menu)
        more.pack(side="right")
        self._refresh_svs()

    def _button(self, master, text, command):
        return tk.Button(master, text=text, command=command, bg=CARD2, fg=TEXT, activebackground=LINE,
                         activeforeground=TEXT, relief="flat", bd=0, padx=12, pady=6, font=(FONT, 9, "bold"),
                         cursor="hand2")

    def _check(self, master, text, var, command):
        return tk.Checkbutton(master, text=text, variable=var, command=command, bg=CARD, fg=TEXT,
                              selectcolor=CARD2, activebackground=CARD, activeforeground=TEXT,
                              font=(FONT, 9), highlightthickness=0, bd=0)

    def _section(self, master, title):
        tk.Label(master, text=title.upper(), bg=CARD, fg=MUTED, font=(FONT, 8, "bold")).pack(
            anchor="w", padx=12, pady=(10, 0))

    def _save_squads(self) -> None:
        self.settings.set("gather_squads", [n for n, v in self.squad_vars.items() if v.get()])

    def _set_gpu_ocr(self, on: bool) -> None:
        from farm import gpu_ocr
        self.settings.set("gpu_ocr", on)
        gpu_ocr.ENABLED["on"] = on
        if on:
            gpu_ocr.warm_up()
        self._show_gpu_state()

    def _show_gpu_state(self) -> None:
        """The GPU reader's state under its switch (a look again in 3 s while it loads)."""
        from farm import gpu_ocr
        if self.closed or not hasattr(self, "gpu_label"):
            return
        text = gpu_ocr.status_text() if gpu_ocr.ENABLED["on"] else "wyłączony"
        try:
            self.gpu_label.configure(text="stan: " + text)
        except tk.TclError:
            return
        if gpu_ocr.ENABLED["on"] and gpu_ocr.STATE["state"] == "not loaded":
            self.root.after(3000, self._show_gpu_state)

    def _save_kinds(self) -> None:
        kinds = [k for k, v in self.kind_vars.items() if v.get()]
        if not kinds:                       # at least one resource
            self.kind_vars["Farmland"].set(True)
            kinds = ["Farmland"]
        self.settings.set("gather_kinds", kinds)

    def _save_train(self) -> None:
        try:
            self.settings.set("train_limit", max(0, min(200000, int(self.train_var.get()))))
        except (tk.TclError, ValueError):
            pass

    def _save_reserve(self) -> None:
        try:
            self.settings.set("spend_reserve_m", max(0, min(5000, int(self.reserve_var.get()))))
        except (tk.TclError, ValueError):
            pass

    def show_resources(self) -> None:
        """A window with the stocks of the last 7 days (diagnostics/zasoby.csv): one line each."""
        from farm import resources
        hist = resources.history(days=7)
        win = tk.Toplevel(self.root)
        win.title("Zasoby — 7 dni")
        win.configure(bg=BG)
        Wc, Hc, pad = 760, 360, 50
        c = tk.Canvas(win, width=Wc, height=Hc, bg=CARD, highlightthickness=0)
        c.pack(padx=10, pady=10)
        if len(hist) < 2:
            c.create_text(Wc // 2, Hc // 2, text="Za mało zapisów — bot zapisuje stan co godzinę.",
                          fill=TEXT, font=(FONT, 11))
            return
        colors = {"Zent": "#e0b341", "Food": "#e0605a", "Wood": "#a8784a", "Electricity": "#5aa0e0"}
        t0, t1 = hist[0][0], hist[-1][0]
        top = max(max(v.values()) for _, v in hist) * 1.05 or 1
        def xy(t, v):
            return pad + (Wc - 2 * pad) * (t - t0) / max(1, t1 - t0), Hc - pad - (Hc - 2 * pad) * v / top
        for i in range(5):                                        # the value grid
            v = top * i / 4
            _, y = xy(t0, v)
            c.create_line(pad, y, Wc - pad, y, fill=LINE)
            c.create_text(pad - 6, y, text=resources.fmt_stock(v) if v else "0", anchor="e", fill=MUTED, font=(FONT, 8))
        day = 86400
        start = (int(t0) // day + 1) * day
        for t in range(start, int(t1) + 1, day):                   # the days
            x, _ = xy(t, 0)
            c.create_line(x, pad, x, Hc - pad, fill=LINE, dash=(2, 4))
            c.create_text(x, Hc - pad + 12, text=time.strftime("%d.%m", time.localtime(t)), fill=MUTED, font=(FONT, 8))
        for k in resources.KINDS:
            pts = [p for t, v in hist for p in xy(t, v[k])]
            c.create_line(*pts, fill=colors[k], width=2)
            x, y = xy(hist[-1][0], hist[-1][1][k])
            c.create_text(Wc - pad + 4, y, text=resources.PL[k], anchor="w", fill=colors[k], font=(FONT, 8, "bold"))
        tk.Label(win, text=resources.summary(hist), bg=BG, fg=TEXT, font=(FONT, 9), wraplength=760,
                 justify="left").pack(padx=10, pady=(0, 10), anchor="w")

    def _save_idle(self) -> None:
        try:
            self.settings.set("idle_seconds", max(5, min(600, int(self.idle_var.get()))))
        except (tk.TclError, ValueError):
            pass

    def _refresh_svs(self) -> None:
        s = self.settings
        st, until = s["svs_enemy_state"], float(s["svs_until"] or 0)
        if st and until > time.time():
            self.svs_label.configure(text=f"#{st} do {dt.datetime.fromtimestamp(until):%d.%m %H:%M}")
        else:
            self.svs_label.configure(text="brak SvS — każdy stan")

    def set_svs(self) -> None:
        from tkinter import simpledialog
        txt = simpledialog.askstring("SvS", "Numer stanu przeciwnika (puste = koniec SvS):", parent=self.root)
        if txt is None:
            return
        txt = txt.strip().lstrip("#")
        if not txt:
            self.settings.d.update(svs_enemy_state=None, svs_until=0)
            self.settings.save()
            self._refresh_svs()
            self._refresh_places()
            return
        if not txt.isdigit() or int(txt) == 772:
            messagebox.showinfo("SvS", "Podaj numer stanu (nie 772).", parent=self.root)
            return
        days = simpledialog.askinteger("SvS", "Ile dni trwa SvS?", parent=self.root, minvalue=1, maxvalue=14,
                                       initialvalue=3)
        if days is None:
            return
        self.settings.d.update(svs_enemy_state=int(txt), svs_until=time.time() + days * 86400)
        self.settings.save()
        self._refresh_svs()
        self._refresh_places()

    # -- bounty places (coordinates) -------------------------------------------------
    def _refresh_places(self) -> None:
        from farm.settings import place_text
        from peva.hands.trucks import allowed_state
        enemy = self.settings["svs_enemy_state"]
        self.place_list.delete(0, "end")
        for p in self.settings["bounty_places"]:
            mark = "➖" if not p["on"] else ("✅" if allowed_state(p["state"], enemy) else "⛔")
            self.place_list.insert("end", f"{mark}  {place_text(p)}")

    def _ask_place(self, start: str = ""):
        from tkinter import simpledialog
        from farm.settings import parse_place
        txt = simpledialog.askstring(
            "Miejsce bounty", "Wklej skopiowane z gry (np. Empty Land [#:769 X:486 Y:421])\n"
                              "albo wpisz: stan X Y nazwa, np. 773 545 48 obóz",
            parent=self.root, initialvalue=start)
        if txt is None:
            return None
        p = parse_place(txt)
        if p is None:
            messagebox.showinfo("Miejsce bounty", "Wpisz trzy liczby: stan, X, Y (np. 773 545 48).", parent=self.root)
            return None
        if p["state"] == 772:
            messagebox.showinfo("Miejsce bounty", "Stanu 772 bot nigdy nie plądruje.", parent=self.root)
            return None
        return p

    def _selected_place(self):
        sel = self.place_list.curselection()
        if not sel:
            messagebox.showinfo("Miejsca bounty", "Zaznacz miejsce na liście.", parent=self.root)
            return None
        return sel[0]

    def paste_places(self) -> None:
        """The game's "copy coordinates" text from the clipboard ("Empty Land [#:769 X:486 Y:421]"),
        one place per line -- straight into the list."""
        from farm.settings import parse_place, place_text
        try:
            text = self.root.clipboard_get()
        except tk.TclError:
            text = ""
        got, bad = [], 0
        for line in text.splitlines():
            if not line.strip():
                continue
            p = parse_place(line)
            if p is None or p["state"] == 772:
                bad += 1
                continue
            self.settings.set_place(p)
            got.append(place_text(p))
        self._refresh_places()
        if got:
            self.note("miejsca bounty dodane: " + ", ".join(got))
        if not got or bad:
            messagebox.showinfo("Miejsca bounty",
                                (f"Dodane: {len(got)}. " if got else "") +
                                "W schowku nie ma współrzędnych z gry (np. Empty Land [#:769 X:486 Y:421]). "
                                "Stanu 772 bot nie plądruje.", parent=self.root)

    def add_place(self) -> None:
        p = self._ask_place()
        if p is not None:
            self.settings.set_place(p)
            self._refresh_places()

    def edit_place(self) -> None:
        i = self._selected_place()
        if i is None:
            return
        old = self.settings["bounty_places"][i]
        p = self._ask_place(f"{old['state']} {old['x']} {old['y']} {old['name']}".strip())
        if p is not None:
            p["on"] = old["on"]
            self.settings.set_place(p, i)
            self._refresh_places()

    def toggle_place(self) -> None:
        i = self._selected_place()
        if i is None:
            return
        self.settings["bounty_places"][i]["on"] = not self.settings["bounty_places"][i]["on"]
        self.settings.save()
        self._refresh_places()

    def remove_place(self) -> None:
        i = self._selected_place()
        if i is None:
            return
        from farm.settings import place_text
        if messagebox.askyesno("Miejsca bounty", f"Usunąć {place_text(self.settings['bounty_places'][i])}?",
                               parent=self.root):
            self.settings.remove_place(i)
            self._refresh_places()

    def change_box(self) -> None:
        """Another farm account = the game in another Sandboxie box (operator 09.12). The panel
        is built again on that box; its plan, log and reports are its own."""
        from tkinter import simpledialog
        if self.busy:
            messagebox.showinfo("farmLastZ", "Bot coś teraz robi — spróbuj za chwilę.", parent=self.root)
            return
        known = [b for b in dict.fromkeys(["PEva"] + list(self.settings["sandboxes"]) + [self.box]) if b]
        txt = simpledialog.askstring(
            "Konto farmy", "Nazwa piaskownicy Sandboxie z grą konta farmy (dokładnie jak w Sandboxie).\n"
                           "Znane: " + ", ".join(known), parent=self.root, initialvalue=self.box)
        if txt is None:
            return
        txt = txt.strip()
        if not re.fullmatch(r"[A-Za-z0-9_]{1,32}", txt):
            messagebox.showinfo("Konto farmy", "Nazwa piaskownicy: litery, cyfry i _ (jak w Sandboxie).", parent=self.root)
            return
        if txt == self.box:
            return
        if not messagebox.askyesno(
                "Konto farmy", f"Bot przełączy się na piaskownicę „{txt}”.\n\nTo musi być konto FARMY — nigdy "
                               "Twoje główne konto. Bot sprawdzi piaskownicę, proces i okno, a gdy coś się nie "
                               "zgadza, nic nie zrobi.\n\nPrzełączyć?", parent=self.root):
            return
        self.settings.d["sandbox"] = "" if txt == "PEva" else txt
        self.settings.d["sandboxes"] = [b for b in dict.fromkeys(list(self.settings["sandboxes"]) + [txt])]
        self.settings.save()
        self.restart = True
        self.close()

    def toggle_lang(self) -> None:
        """PL <-> EN at once: the panel is closed and built again in the other language
        (the bot's day, plan and settings stay; main.py opens the new panel)."""
        if self.busy:
            messagebox.showinfo("farmLastZ", "Bot coś teraz robi — spróbuj za chwilę.", parent=self.root)
            return
        new = "pl" if str(self.settings["lang"]).startswith("en") else "en"
        self.settings.set("lang", new)
        self.restart = True
        self.close()

    def shield_gone(self) -> None:
        """The operator: no shield on (it was broken / not used): the counter to zero, and
        a new one may be put on at once if attacked (no 8 h wait after the last one)."""
        self.state.d["shield_until"] = 0
        self.state.save()
        self.attack.last_shield = float("-inf")
        self.attack.clear(time.time())            # old signs (your own march's swords) do not count
        self.buster_checked = 0
        self.note("tarcza: licznik wyzerowany ręcznie (tarczy nie ma)")

    # -- shield pause ("Main łupi") --------------------------------------------------
    def shield_paused(self) -> bool:
        return float(self.settings["shield_pause_until"] or 0) > time.time()

    def main_plunders(self) -> None:
        """Your main account plunders the farm: for 1 h the red screen is not an attack
        to answer with a shield (and no busterday shield either)."""
        if self.shield_paused():
            self.settings.set("shield_pause_until", 0)
            self.note("tarcza: pauza wyłączona ręcznie")
        else:
            self.settings.set("shield_pause_until", time.time() + 3600)
            self.note("tarcza: main łupi — bez tarczy przez 1 h; wszystkie oddziały pełne na zbieranie")
            try:                              # the squads out now, before the first hit lands
                self.schedule.last["gather"] = float("-inf")
            except Exception:  # noqa: BLE001
                pass
            self.chests_due = bool(self.settings["chests_on"])   # then food / wood out of the chests

    # -- recorded tasks -------------------------------------------------------------
    def _refresh_recorded(self) -> None:
        self.rec_list.delete(0, "end")
        for x in self.settings["recorded"]:
            every = "raz dziennie" if x["every_h"] >= 24 else f"co {x['every_h']:g} h"
            self.rec_list.insert("end", f"{'✅' if x['on'] else '➖'}  {x['name']}  ·  {every}  ·  {Path(x['dir']).name}")

    def _selected_recorded(self):
        sel = self.rec_list.curselection()
        if not sel:
            messagebox.showinfo("Nagrania", "Zaznacz nagranie na liście.", parent=self.root)
            return None
        return self.settings["recorded"][sel[0]]

    def add_recorded(self) -> None:
        from tkinter import filedialog, simpledialog
        from farm.replay import check_recording, load_steps
        start = ROOT / "diagnostics"
        start.mkdir(exist_ok=True)
        folder = filedialog.askdirectory(parent=self.root, initialdir=str(start),
                                         title="Wybierz folder nagrania (record_…)")
        if not folder:
            return
        folder = Path(folder)
        steps = load_steps(folder)
        probs = check_recording(steps)
        if probs:
            messagebox.showwarning("Nagranie", "Tego nagrania bot nie będzie powtarzał:\n\n" + "\n".join(probs[:6]),
                                   parent=self.root)
            return
        name = simpledialog.askstring("Nagranie", f"Kroków: {len(steps)}.\nNazwa zadania (np. „codzienne misje”):",
                                      parent=self.root)
        if not name or not name.strip():
            return
        every = simpledialog.askfloat("Nagranie", "Co ile godzin powtarzać? (24 = raz dziennie, po resecie)",
                                      parent=self.root, minvalue=1, maxvalue=24, initialvalue=24)
        if every is None:
            return
        try:
            rel = folder.resolve().relative_to(ROOT.resolve())
            where = str(rel)
        except ValueError:
            where = str(folder)
        self.settings.add_recorded(name.strip(), where, every)
        self._refresh_recorded()
        self.note(f"nagranie dodane: {name.strip()} ({len(steps)} kroków, co {every:g} h)")

    def toggle_recorded(self) -> None:
        x = self._selected_recorded()
        if x is None:
            return
        x["on"] = not x["on"]
        self.settings.save()
        self._refresh_recorded()

    def remove_recorded(self) -> None:
        x = self._selected_recorded()
        if x is None or not messagebox.askyesno("Nagrania", f"Usunąć zadanie „{x['name']}”? (nagranie zostaje "
                                                            f"w folderze)", parent=self.root):
            return
        self.settings.remove_recorded(x["name"])
        self._refresh_recorded()

    def run_recorded_now(self) -> None:
        x = self._selected_recorded()
        if x is None:
            return
        self.schedule.last["rec:" + x["name"]] = float("-inf")
        d = self.state._day()
        (d.get("checked") or {}).pop("rec:" + x["name"], None)
        self.state.save()
        self.status = f"„{x['name']}” — zaraz, gdy puścisz myszkę"

    # -- the day's report ----------------------------------------------------------
    def maybe_report(self) -> None:
        """A new game day is about to start: write down how the old one ended
        (diagnostics/farm_dzien_DATA.txt) before its counters are reset."""
        d = self.state.d
        old = d.get("day")
        if not old or old == self.state.today():
            return
        try:
            import datetime as _dt
            wd = _dt.date.fromisoformat(old).weekday()
            rows = plan.rows(d, self.settings["tasks"], wd, self.settings["recorded"], self.settings["saga_on"])
            out = ROOT / "diagnostics"
            out.mkdir(exist_ok=True)
            lines = [tr(f"Dzień gry {old} — {plan.summary(d, self.settings['tasks'], wd, self.settings['recorded'])}"), ""]
            lines += [f"{r.mark} {tr(r.label):<40} {tr(r.counter):<14} {tr(r.note)}" for r in rows]
            try:
                from farm import daysum, resources
                start = _dt.datetime.fromisoformat(old + "T03:00").timestamp()
                lines += ["", tr("Podsumowanie dnia:")] + ["  " + tr(x) for x in
                                                          daysum.lines(d, resources.history(days=3), start, start + 86400)]
            except Exception:  # noqa: BLE001 -- the report is written anyway
                pass
            (out / f"farm_dzien{self.tag}_{old}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
            self.note(f"raport dnia {old}: " + plan.summary(d, self.settings["tasks"], wd, self.settings["recorded"]))
            try:
                from farm import daysum
                self.note("podsumowanie dnia: " + daysum.one_line(d))
            except Exception:  # noqa: BLE001
                pass
        except (OSError, ValueError):
            pass
        self.state._day()                      # now the new day begins (counters reset)

    def open_reports(self) -> None:
        win = tk.Toplevel(self.root, bg=BG)
        win.title("farmLastZ — raporty dni")
        txt = tk.Text(win, width=110, height=32, wrap="none", font=("Consolas", 9), bg=CARD, fg=TEXT,
                      relief="flat", padx=10, pady=8)
        txt.pack(fill="both", expand=True)
        files = sorted((ROOT / "diagnostics").glob(f"farm_dzien{self.tag}_2*.txt"), reverse=True)[:7]
        parts = []
        for f in files:
            try:
                parts.append(f.read_text(encoding="utf-8"))
            except OSError:
                pass
        try:
            import datetime as _dt
            from farm import daysum, resources
            g = self._game_day()
            start = _dt.datetime.fromisoformat(f"{g:%Y-%m-%d}T03:00").timestamp()
            today = [tr("Dziś do tej pory (dzień gry %s):") % f"{g:%Y-%m-%d}"] + \
                ["  " + tr(x) for x in daysum.lines(self.state._day(), resources.history(days=2), start, None)]
            parts.insert(0, "\n".join(today))
        except Exception:  # noqa: BLE001
            pass
        txt.insert("1.0", "\n\n".join(parts) if parts else "Jeszcze nie ma raportu — pierwszy powstanie po resecie (03:00).")
        txt.configure(state="disabled")

    # -- the switch ------------------------------------------------------------
    def toggle_bot(self) -> None:
        self.settings.set("bot_on", not self.settings["bot_on"])
        if self.settings["bot_on"]:
            self.schedule.day = None            # switched on: look at the whole plan again
        self.status = "włączony" if self.settings["bot_on"] else "wyłączony"

    def do_all_now(self) -> None:
        self.schedule.day = None                # the next tick: everything due at once
        if not self.settings["bot_on"]:
            self.toggle_bot()
        self.status = "robię wszystko, co otwarte — puść myszkę"

    # -- helpers ---------------------------------------------------------------
    def _verified_window(self):
        e = self.eyes
        try:
            if e.binding is None or not e.binding_verified():
                return None
            g = e.reader.geometry(e.binding.hwnd)
            return (e.binding.hwnd, g.client) if g else None
        except (OSError, RuntimeError, AttributeError):
            return None

    def _verifier(self, top: bool = False) -> Verifier:
        from peva.eyes.ocr import ocr_words
        from peva.hands.clipboard import WinClipboard
        tabs = self.eyes.calibration.chat_tabs
        region = (max(0.0, tabs.region.rect.x - 0.01), min(1.0, tabs.region.rect.x + tabs.region.rect.w + 0.01)) \
            if tabs is not None else None
        os_layer = self.os if top else AbortableOS(self.os, self.abort)
        from farm import gpu_ocr
        # the shield path (top) never waits for the shadow reader on the graphics card
        reader = gpu_ocr.hybrid(ocr_words) if top else \
            self._shadow().wrap(ocr_words, primary=lambda: self.settings.d.get("ocr_primary", "rapid"))
        v = Verifier(os_layer, self._verified_window, self.eyes.frame_after,
                     self._noting_where(reader), WinClipboard(), region=region)
        v.insist = top                   # the shield: a moving mouse is waited out, not obeyed
        return v

    def _shadow(self):
        """Tryb cienia (plan, sesja 3, W1): one background second reader for the whole app."""
        if getattr(self, "shadow", None) is None:
            from farm.ocr_shadow import Shadow
            self.shadow = Shadow(ROOT / "diagnostics", tag=getattr(self, "tag", ""),
                                 context=lambda: getattr(self, "status", ""),
                                 enabled=lambda: bool(self.settings.d.get("ocr_shadow", True)),
                                 hold=lambda: self.abort.is_set() or (self.busy and self.current in TOP_TASKS))
        return self.shadow

    def _noting_where(self, ocr):
        """Every whole-frame read also names the window it came from (farm/screens.py):
        no OCR of its own, only the words the bot read anyway."""
        from farm import screens

        def read(image, *a, **k):
            words = ocr(image, *a, **k)
            try:
                if image is not None and image.width >= 900:          # a whole frame, not a crop
                    self.where_now = (screens.where(words), time.time())
            except Exception:  # noqa: BLE001
                pass
            return words
        return read

    def where_text(self) -> str:
        """The window named from the last whole-frame read (if fresh), else ""."""
        name, t = getattr(self, "where_now", (None, 0.0))
        return name if (name and time.time() - t < 20) else ""

    def _scene(self):
        snap = self.eyes.last_snapshot
        return snap.scene.label if (snap and snap.scene is not None) else None

    def _routines(self, top: bool = False) -> FarmRoutines:
        v = self._verifier(top)

        def frame():
            return self.eyes.frame_after(time.monotonic() - 0.2, 2.0)
        img = self.eyes.frame_after(time.monotonic() - 1.0, 1.0)
        W = img.width if img is not None else 1280
        tabs = self.eyes.calibration.chat_tabs
        panel = (int(tabs.region.rect.x * W), int((tabs.region.rect.x + tabs.region.rect.w) * W)) \
            if tabs is not None else (int(0.37 * W), int(0.63 * W))
        return FarmRoutines(v, self._scene, frame, panel)

    def _count_shield(self, r) -> None:
        """The day's summary: an 8h shield really used (its "Use" pressed) counts once."""
        if any("tarcza 8h użyta" in x for x in (r.log or [])):
            d = self.state._day()
            d["shields_used"] = int(d.get("shields_used") or 0) + 1
            self.state.save()

    def _refit_later(self) -> None:
        if getattr(self, "_refit_job", None):
            self.root.after_cancel(self._refit_job)
        self._refit_job = self.root.after(120, self._refit)

    def _refit(self) -> None:
        """Every cell cut to its column's width now (the window may have been resized)."""
        self._refit_job = None
        m = self._tree_font.measure
        w = {c: int(self.tree.column(c, "width")) - 14 for c in ("what", "count", "note")}
        for iid, (label, counter, note, _full) in list(self._plan_full.items()):
            if not self.tree.exists(iid):
                self._plan_full.pop(iid, None)
                continue
            self.tree.set(iid, "what", fit(label, w["what"], m))
            self.tree.set(iid, "count", fit(counter, w["count"], m))
            self.tree.set(iid, "note", fit(note, w["note"], m))

    def _plan_tip(self, e) -> None:
        """The mouse over a row: the whole task, counter and last result in a small box."""
        iid = self.tree.identify_row(e.y)
        full = self._plan_full.get(iid)
        if not full:
            self._plan_tip_hide()
            return
        label, counter, note, whole = full
        text = label + (f"  ·  {counter}" if counter else "") + (f"\n{whole or note}" if (whole or note) else "")
        tip = getattr(self, "_tip", None)
        if tip is None:
            tip = self._tip = tk.Toplevel(self.root)
            tip.overrideredirect(True)
            tip.attributes("-topmost", True)
            self._tip_label = tk.Label(tip, bg=CARD2, fg=TEXT, font=(FONT, 10), justify="left",
                                       wraplength=460, padx=8, pady=5, relief="solid", borderwidth=1)
            self._tip_label.pack()
        if self._tip_label.cget("text") != text:
            self._tip_label.configure(text=text)
        x, y = e.x_root + 16, e.y_root + 14
        tip.update_idletasks()
        sw = self.root.winfo_screenwidth()
        if x + tip.winfo_reqwidth() > sw:                   # keep it on a small screen
            x = max(0, e.x_root - tip.winfo_reqwidth() - 8)
        tip.geometry(f"+{x}+{y}")
        tip.deiconify()

    def _plan_tip_hide(self) -> None:
        if getattr(self, "_tip", None) is not None:
            self._tip.withdraw()

    def _save_failure(self, r) -> str:
        if not (r.failure and r.failure[0] is not None):
            return ""
        try:
            d = self.state._day()
            d["failures"] = int(d.get("failures") or 0) + 1
        except Exception:  # noqa: BLE001
            pass
        shot, words, seen = r.failure
        stamp = time.strftime("%Y%m%d_%H%M%S")
        out = ROOT / "diagnostics"
        out.mkdir(exist_ok=True)
        try:
            shot.save(out / f"routine_{stamp}.png")
            (out / f"routine_{stamp}.txt").write_text(
                f"krok: {seen}\n" + (f"ekran: {self._where_words(words)}\n") + "\n".join(f"{w.text}\t{w.x:.0f},{w.y:.0f} {w.w:.0f}x{w.h:.0f}" for w in words),
                encoding="utf-8")
        except OSError:
            return ""
        return f"diagnostics/routine_{stamp}.png"

    @staticmethod
    def _where_words(words) -> str:
        from farm import screens
        try:
            return screens.where(words) or "nie rozpoznany"
        except Exception:  # noqa: BLE001
            return "nie rozpoznany"

    def _can_move(self, need_s: float | None = None) -> bool:
        """Bot on, Windows, not busy, the verified game window, and you away."""
        if not self.settings["bot_on"] or self.os is None or self.busy or self.recorder is not None:
            return False
        if self._verified_window() is None:
            return False
        idle = self.os.idle_seconds()
        need = float(self.settings["idle_seconds"]) if need_s is None else need_s
        if idle < need:
            self.status = f"czekam, aż odejdziesz od myszki/klawiatury ({idle:.0f}/{need:.0f} s)"
            return False
        return True

    def _start(self, name: str, status: str, work) -> None:
        """Run `work(r)` on a thread with fresh routines; its line goes to the log."""
        top = name in TOP_TASKS
        # the chopper's end is never stopped for another task, but the shield goes first
        # (operator 11.12: "of course the shield is more important than everything")
        r = self._routines(top and name != "chopper_end")
        self.busy = True
        self.current = name
        self.status = status

        def go():
            line = ""
            try:
                line = work(r) or ""
            except Interrupted:
                why = getattr(self, "abort_why", "")
                line = (f"{name}: PRZERWANE — końcówka choppera" if why == "chopper"
                        else f"{name}: PRZERWANE — kończy się sobotnia tarcza" if why == "busterday"
                        else f"{name}: PRZERWANE — atak na bazę, najpierw tarcza")
            except Exception as exc:  # noqa: BLE001
                r.log.append(f"{type(exc).__name__}: {exc}")
            finally:
                self.current = None
                self.busy = False
            saved = self._save_failure(r)
            self.note(line + (" | " + "; ".join(r.log) if r.log else "") + (f" | zapis: {saved}" if saved else ""))
            self.root.after(0, lambda: setattr(self, "status", tr(line or name) + (" — " + tr(r.log[-1]) if r.log else "")))

        threading.Thread(target=go, daemon=True, name=f"farm-{name}").start()

    # -- the loop ----------------------------------------------------------------
    def tick(self) -> None:
        if self.closed:
            return
        try:
            self.maybe_report()
            self.update_window_shape()
            self.watch_tint()
            self.check_shield_mail()
            self.preempt_for_shield()
            self.update_chopper_end()
            if self.attack.alarm(time.time()) and self.settings["shield_on_attack"] \
                    and not self.shield_paused() and self._can_move(SHIELD_IDLE_S):
                self.update_guard()           # an attack: the hands after only a few quiet seconds
            elif self.busterday_due() and self._can_move(SHIELD_IDLE_S):
                self.update_busterday()       # Saturday's shield ending: as urgent as an attack
            elif self._can_move():
                self.update_guard() or self.update_busterday() or self.update_recovery() \
                    or self.update_chests() or self.update_walls() or self.update_saga() or self.update_season() \
                    or self.update_hunt() or self.update_help() or self.update_tasks()
            self.update_view()
            self.log_activity()
        finally:
            if not self.closed:
                self._tick_id = self.root.after(700, self.tick)

    def _game_day(self):
        from peva.hands.events import game_now
        return game_now(self.state.d.get("offset_h", -2))

    def pre_reset_sweep(self, g) -> None:
        """45 min before the game's reset (its midnight): one more round of everything that is
        lost at the reset -- trucks, bounty, donations, events, gifts, mail, radar -- whatever
        their own interval says. Tasks already finished today stay skipped. (After the reset
        the new day starts every task at once anyway.)"""
        mins_left = (24 * 60) - (g.hour * 60 + g.minute)
        if mins_left > PRE_RESET_MIN:
            return
        d = self.state._day()
        if d.get("pre_reset_sweep"):
            return
        d["pre_reset_sweep"] = True
        self.state.save()
        for n in PRE_RESET_TASKS:
            self.schedule.last[n] = float("-inf")
        self.note(f"przed resetem (za {mins_left} min): ostatnia runda — "
                  + ", ".join(plan.task_label(n) for n in PRE_RESET_TASKS))

    def update_tasks(self) -> bool:
        now = time.time()
        g = self._game_day()
        rec = self.settings["recorded"]
        if self.schedule.new_day(g.date(), self.state._day().get("checked") or {}):
            todo = plan.todo_tasks(self.state._day(), self.settings["tasks"], g.weekday(), rec)
            self.note(f"plan dnia {g:%a %d.%m}: do zrobienia: "
                      + (", ".join(plan.task_label(t) for t in todo) if todo else "nic otwartego") + " → robię po kolei")
        self.pre_reset_sweep(g)
        finished = plan.finished_today(self.state._day(), bool(self.settings["bounty_plunder_live"]))
        due = self.schedule.due(now, self.settings["tasks"], self.state.pending(), finished) + \
            recorded_due(rec, self.state._day().get("checked") or {}, self.schedule.last, now)
        if not due:
            if not self.busy:
                self.status = "wszystko na teraz zrobione — czekam na następne"
            return False
        if now - self.last_base_seen > 8:
            # the last task left something open (09.12: a Boomer's popup -> gifts, mail and
            # donations failed at once): back to the base first, the task right after
            # (10.12 04:52: 30 tries in 30 s on a "VICTORY" screen -> the hour's limit gone at
            # once and the bot stood still): tries one after another wait longer each time
            fails = sum(1 for t in self.recover_times if t > self.last_base_seen)
            gap = RECOVER_GAPS_S[min(fails, len(RECOVER_GAPS_S) - 1)]
            if self.recover_times and now - self.recover_times[-1] < gap:
                return False
            self.recover_times = [t for t in self.recover_times if now - t < 3600]
            if len(self.recover_times) < RECOVERS_PER_HOUR:
                self.recover_times.append(now)
                self._start("recover", "przed następnym zadaniem — wracam do bazy…", self._recover_work)
                return True
        name = due[0]
        self.schedule.started(name, now)
        status = STATUS.get(name) or f"powtarzam nagranie „{name[4:]}”…"
        self._start(name, status, lambda r: self._run_task(name, r))
        return True

    def _run_task(self, name: str, r) -> str:
        line = self.runner.run(name, r)
        if name == "chopper" and "chopper #" in (line or ""):
            # a chopper on: the chat is looked at every 2 min for the next 15 (operator 11.12:
            # "focus on the chopper -- do something quick in between, then back to it")
            self.chopper_focus_until = time.time() + CHOPPER_FOCUS_S
        return line

    def chopper_focus(self) -> None:
        now = time.time()
        if now < getattr(self, "chopper_focus_until", 0.0) and self.settings.task_on("chopper") \
                and now - self.schedule.last.get("chopper", float("-inf")) > CHOPPER_FOCUS_EVERY_S:
            self.schedule.last["chopper"] = float("-inf")

    def update_help(self) -> bool:
        if not self.settings.task_on("help") or time.time() - self.last_help < HELP_EVERY_S:
            return False
        self.last_help = time.time()
        from peva.hands.chores import help_button
        img = self.eyes.frame_after(time.monotonic() - 1.0, 0.5)
        spot = help_button(img) if img is not None else None
        if spot is None:
            return False

        def work(r):
            r.v.click_tab(img, spot, lambda w, h: True)
            time.sleep(1.0)
            self.helps += 1
            return f"pomoc sojusznikom (dziś {self.helps}×)"
        self._start("help", "pomagam sojusznikom…", work)
        return True

    def update_guard(self) -> bool:
        """The screen pulses red (a march at the base): check and use the 8h shield."""
        if not self.settings["shield_on_attack"] or self.shield_paused():
            return False
        from peva.hands.shield import FRAME_ON, SAMPLES, TINT_ON, Shield
        now = time.time()
        if not self.attack.alarm(now):
            return False
        self.attack.last_try = now
        w = self.attack                                  # why the alarm -- to check it in the log
        self.note("atak: alarm — czerwień %d×, ramka %d× (max %.0f), miecze z syreną %d×" % (
            sum(v >= TINT_ON for _, v in w.tints), sum(v >= FRAME_ON for _, v in w.frames),
            max((v for _, v in w.frames), default=0), sum(v for _, v in w.swords)))

        # straight to the shield only when the red frame AND the siren + swords say attack
        swords = any(v for _, v in self.attack.swords) and any(v >= FRAME_ON for _, v in self.attack.frames)

        red = (sum(v >= TINT_ON for _, v in w.tints) >= SAMPLES
               or sum(v >= FRAME_ON for _, v in w.frames) >= 2)

        def work(r):
            sh = Shield(r)
            used = sh.run(swords=swords, red=red)
            self._count_shield(r)
            if used:
                self.attack.last_shield = time.time()
                self.state.d["shield_until"] = time.time() + (sh.left if sh.left else SHIELD_S)
                self.state.save()
            return "tarcza 8h użyta (atak)" if used else "atak: tarcza nie użyta"
        self._start("shield", "ATAK na bazę — sprawdzam i używam tarczy 8h…", work)
        return True

    def update_chopper_end(self) -> bool:
        """An alliance chopper ends soon: the bot must be there to tap. A running task is
        stopped (like for the shield); the chopper's end goes before every other task."""
        if not self.settings.task_on("chopper") or self.abort.is_set() and self.busy:
            return False
        from farm.chopper import Chopper
        rec = Chopper(None, self.state).due()
        if rec is None:
            return False
        if self.busy:
            if self.current not in TOP_TASKS:
                self.abort_why = "chopper"
                self.abort.set()
                self.note(f"chopper: przerywam „{self.current}” — końcówka choppera za chwilę")
            return False
        if not self._can_move(SHIELD_IDLE_S):
            return False
        self._start("chopper_end", "chopper sojuszu: końcówka — szybkie klikanie…",
                    lambda r: Chopper(r, self.state, abort=self.abort).finish(rec))
        return True

    def watch_ticker(self, img) -> None:
        """The chat line under the map: "Explore Treasure" -> the chopper task at once."""
        now = time.time()
        if now - self.last_ticker < TICKER_EVERY_S or not self.settings.task_on("chopper"):
            return
        self.last_ticker = now
        try:
            from farm.chopper import ticker_says
            from peva.eyes.ocr import ocr_words
            W, H = img.size
            crop = img.crop((int(0.06 * W), int(0.945 * H), int(0.45 * W), H))
            crop = crop.resize((crop.width * 2, crop.height * 2))
            words = ocr_words(crop)
            line = " ".join(w.text for w in words)
            # the same chat line stays there until another message: only a NEW line is a hint
            # (10.12 06:37-07:04: one old line made a check every minute, half an hour long)
            # one OCR read differs from the next ("[ State 7··" / "[State 7..."): at most every 5 min
            # (11.12 03:09-03:49: a check every 30-60 s, the same card each time)
            if ticker_says(words) and line != self.last_ticker_line \
                    and self.schedule.last.get("chopper", 0) < now - CHOPPER_FOCUS_EVERY_S:
                self.last_ticker_line = line
                self.schedule.last["chopper"] = float("-inf")
                self.chopper_focus_until = now + CHOPPER_FOCUS_S
                self.note("chopper: w czacie „Explore Treasure” — sprawdzam")
        except Exception:  # noqa: BLE001 -- the ticker is only a hint
            pass

    def watch_dots(self, img) -> None:
        """A red badge over Mail / Alliance / Hot Events / Event Center: that task at once
        (at most every 2 h per icon -- some badges stay red). Other icons: noted once a day."""
        now = time.time()
        if now - self.last_dots < DOTS_EVERY_S:
            return
        self.last_dots = now
        try:
            from farm import gpu_ocr, reddots
            from peva.eyes.ocr import ocr_words
            for label, tasks in reddots.right_column(img, gpu_ocr.hybrid(ocr_words)):
                if now - self.dot_fired.get(label, 0.0) < (DOT_AGAIN_S if tasks else 24 * 3600):
                    continue
                self.dot_fired[label] = now
                todo = [t for t in tasks if self.settings.task_on(t)
                        and now - self.schedule.last.get(t, float("-inf")) > 30 * 60]
                if todo:
                    for t in todo:
                        self.schedule.last[t] = float("-inf")
                    self.note(f"czerwona kropka: {label} — robię teraz: "
                              + ", ".join(plan.task_label(t) for t in todo))
                elif not tasks:
                    self.note(f"czerwona kropka: {label} — bot nie ma do tego zadania")
        except Exception:  # noqa: BLE001 -- only a hint
            pass

    def watch_nurse(self, img) -> None:
        """The nurse (orange visor) in the left column: a heal is done -- collect and heal
        again at once (10.12 01:12: the alliance's help ended it ~15 min before the bot's
        planned look)."""
        now = time.time()
        if now - self.last_nurse < NURSE_EVERY_S or not self.settings.task_on("heal"):
            return
        self.last_nurse = now
        try:
            from farm.heal import find_icon
            last = self.schedule.last.get("heal", 0)
            if last > float("-inf") and now - last > 120 \
                    and find_icon(img, "helmet_icon.png", 0.7, orange=True) is not None:
                self.schedule.last["heal"] = float("-inf")
                self.note("leczenie: wyleczeni czekają (pielęgniarka) — odbieram i leczę dalej")
        except Exception:  # noqa: BLE001 -- only a hint
            pass

    def watch_squads(self, img) -> None:
        """A squad back home ("zz" by its face in the right column) -> gathering at once, not
        at the next half-hour check (09.12 23:33: back, and nothing done till 00:01)."""
        now = time.time()
        if now - self.last_squads < SQUADS_EVERY_S or not self.settings.task_on("gather") \
                or not self.settings["bot_on"]:              # (12.12 21:32: "sending it" with the bot off)
            return
        self.last_squads = now
        try:
            from peva.hands.routines import SQUAD_X, SQUAD_Y, sleeping
            W, H = img.size
            mine = set(self.settings["gather_squads"] or (1, 2, 3))
            d = self.state._day()
            from farm import hunt
            from farm.saga import wants_squad1 as saga_wants
            if (self.settings["hunt_on"] and hunt.wants_squad1(d)) or (self.settings["saga_on"] and saga_wants(d)):
                mine.discard(1)       # 17.12 05:39-06:01: "squad 1 back — sending" every 5 min, kept for hunting
            # only the squads that gather (12.12 06:17-07:47: squad 1, not in the list, every 5 min)
            idle = [n for n, y in SQUAD_Y.items() if n in mine and sleeping(img, SQUAD_X * W, y * H)]
            last = self.schedule.last.get("gather", 0)
            if now - float(self.state._day().get("gather_declined_at") or 0) < 30 * 60:
                # 10.12 16:32-16:38: "zz" by squad 1 in the column, but its march window says it
                # gathers -- every 5 min the same; the column is not believed for half an hour
                idle = []
            if idle and last > float("-inf") and now - last > 5 * 60:
                self.schedule.last["gather"] = float("-inf")
                self.note("zbieranie: oddział %s wrócił (zz) — wysyłam" % ", ".join(map(str, idle)))
        except Exception:  # noqa: BLE001 -- only a hint
            pass

    def preempt_for_shield(self) -> None:
        """An attack while a task runs: stop the task (its next move), the shield next."""
        if not self.busy:
            if self.abort.is_set():
                self.abort.clear()            # the stopped task is gone: the shield goes next
            return
        if (self.current in TOP_TASKS and self.current != "chopper_end") or self.abort.is_set():
            return
        if not self.settings["shield_on_attack"] or self.shield_paused():
            return
        if self.busterday_due():
            # 12.12 10:49-11:05: the shield ended at 11:00:22 while the bot waited -- the
            # Saturday shield's end stops a running task like an attack does
            self.abort_why = "busterday"
            self.abort.set()
            self.status = "sobota: kończy się tarcza — przerywam bieżące zadanie"
            self.note(f"busterday: przerywam „{self.current}” — kończy się tarcza")
            return
        if self.attack.alarm(time.time()):
            self.abort_why = "tarcza"
            self.abort.set()
            self.status = "ATAK na bazę — przerywam bieżące zadanie, zakładam tarczę"
            self.note(f"atak: przerywam „{self.current}” — tarcza ma pierwszeństwo")

    def test_shield(self) -> None:
        """The operator's check: the bot opens our HQ -> Buff -> Peace Shield, reads the time
        left and finds the 8h row and its Use -- and does NOT press it."""
        if self.busy:
            messagebox.showinfo("Tarcza", "Bot coś teraz robi — spróbuj za chwilę.", parent=self.root)
            return
        from peva.hands.shield import Shield

        def work(r):
            sh = Shield(r)
            ok, left = sh.ensure(dry=True)
            if left:
                self.state.d["shield_until"] = time.time() + left      # the panel's counter
                self.state.save()
                return f"test tarczy: jest, zostało {left // 3600} h {left % 3600 // 60} min"
            return "test tarczy: " + ("wiersz 8h i „Use” znalezione (nie kliknięte)" if ok else "coś nie wyszło — patrz dziennik")
        self._start("shield_test", "test tarczy (bez użycia)…", work)

    def watch_tint(self) -> None:
        """Every second, also while a task runs or you play: the attack warning (the red frame,
        the crossed swords). The shield itself waits until the hands are free (operator 09.12:
        react faster -- it was every 5 s)."""
        if not self.settings["shield_on_attack"] or self._verified_window() is None:
            return
        now = time.time()
        if now - self.last_tint < TINT_EVERY_S:
            return
        self.last_tint = now
        from peva.hands.shield import attack_frame, attack_icons, attack_tint
        img = self.eyes.frame_after(time.monotonic() - 1.0, 0.1)
        if img is not None:
            if self._scene() in ("MAPA", "BAZA"):
                self.watch_ticker(img)
                self.chopper_focus()
                if not self.busy:
                    self.watch_dots(img)
            if self._scene() == "MAPA":
                self.watch_squads(img)
            if self._scene() in ("MAPA", "BAZA"):
                self.watch_nurse(img)
            siren, swords = attack_icons(img)             # the red siren + the crossed swords
            if self.busy and self.current in FIGHT_TASKS and self._scene() not in ("MAPA", "BAZA", "CZAT"):
                # our OWN fight (10.12 04:52: a truck plunder's fire and autumn trees read as
                # "red 3×" -> a false alarm stopped the trucks): red there means nothing; only
                # the siren with the swords counts until we are back on the map
                self.attack.add(0.0, now, swords is not None, 0.0, siren is not None)
            else:
                self.attack.add(attack_tint(img), now, swords is not None, attack_frame(img),  # frame: over windows
                                siren is not None)

    def check_shield_mail(self) -> None:
        """scan.live's note of the newest "Peace Shield Deactivated" mail
        (diagnostics/tarcza_z_poczty.json): a shield that ended after the one the bot
        knows of was put on means no shield now -- whatever the timer read said."""
        import json
        path = Path(__file__).resolve().parents[1] / "diagnostics" / "tarcza_z_poczty.json"
        try:
            stamp = path.stat().st_mtime
        except OSError:
            return
        if stamp == getattr(self, "_shield_mail_stamp", None):
            return
        self._shield_mail_stamp = stamp
        try:
            at = float(json.loads(path.read_text(encoding="utf-8")).get("expired_at") or 0)
        except (OSError, ValueError, AttributeError):
            return
        d = self.state.d
        if at <= float(d.get("shield_mail_at") or 0):
            return
        d["shield_mail_at"] = at
        until = float(d.get("shield_until") or 0)
        if at > until - SHIELD_S + 600:            # ended (10 min margin: a replaced shield) after ours went on
            d["shield_until"] = min(until, at) if until else at
            self.note("poczta: tarcza wygasła " + time.strftime("%d.%m o %H:%M:%S", time.localtime(at)))
        self.state.save()

    def update_saga(self) -> bool:
        """Survival Saga (weekly): squad 1 attacks the next Saga zombie whenever it is home;
        stops for the day after a lost fight (farm/saga.py). A look every 6 min, every 2 h
        while the event is off."""
        if not self.settings["saga_on"]:
            return False
        now = time.time()
        if now < getattr(self, "saga_next", 0.0):
            return False
        d = self.state._day()
        if d.get("saga_stop") or (d.get("saga_complete") and d.get("saga_chests_done")) \
                or now < float(d.get("saga_wait_until") or 0):
            return False
        self.saga_next = now + 6 * 60
        from farm.saga import Saga

        def work(r):
            line = Saga(r, d).run()
            d["saga_line"], d["saga_at"] = line, time.time()   # whole: "saga: ..." has its English
            if "wydarzenia teraz nie ma" in line:      # seen earlier today: only a bad look
                self.saga_next = time.time() + 2 * 3600   # 3 misses in a row (saga.MAX_MISSES)
            elif "atak" in line and "nie atakuję" not in line:
                self.saga_next = time.time() + 3 * 60     # back in a minute or two: the next one
            self.state.save()
            return line
        self._start("saga", "saga: sprawdzam zombie z Sagi…", work)
        return True

    def update_walls(self) -> bool:
        """City Walls below 30 %: repaired for diamonds, at most 200 a day (farm/walls.py).
        A look every 15 min while the main plunders and an hour after, else every 3 h."""
        if not self.settings["walls_on"]:
            return False
        now = time.time()
        pause = float(self.settings["shield_pause_until"] or 0)
        every = 15 * 60 if now < pause + 3600 else 3 * 3600
        if now - getattr(self, "walls_checked", 0.0) < every:
            return False
        self.walls_checked = now
        from farm.walls import Walls

        def work(r):
            d = self.state._day()
            w = Walls(r, int(d.get("wall_diamonds") or 0))
            line = w.run()
            d["wall_diamonds"] = w.spent
            self.state.save()
            if w.again:                   # still low after a repair: the next one when the game allows
                from farm.walls import AGAIN_S
                self.walls_checked = time.time() - every + AGAIN_S
            return line
        self._start("walls", "ściana: sprawdzam wytrzymałość…", work)
        return True

    def update_hunt(self) -> bool:
        """Season 2: one Snow Leopard per visit with squad 1 while today's 30 claims last
        (farm/hunt.py, plan S2-6). Waits for squad 1, the season read and the fuel."""
        d = self.state._day()
        d["hunt_on"] = bool(self.settings["hunt_on"] and self.settings["season_on"])
        if not d["hunt_on"]:
            return False
        from farm import hunt
        h = d.get("hunt") or {}
        day = self._game_day().strftime("%Y-%m-%d")
        if h.get("day") == day and int(h.get("claims", 0)) >= hunt.CLAIMS_MAX:
            return False
        now = time.time()
        if now - getattr(self, "hunt_checked", 0.0) < hunt.EVERY_S:
            return False
        if not (d.get("season") or {}).get("resistance"):
            return False                      # the season read first (the resistance)
        self.hunt_checked = now

        def work(r):
            line = hunt.Hunt(r, d, day).run()
            self.state.save()
            return line
        self._start("hunt", "polowanie: Snow Leopard (Frost Core)…", work)
        return True

    def update_season(self) -> bool:
        """Season 2: read Season Buildings into the base model and collect the Icebloom,
        every 3 h (farm/season.py; plan S2-1/S2-2). Spends nothing."""
        if not self.settings["season_on"]:
            return False
        now = time.time()
        if now - getattr(self, "season_checked", 0.0) < 3600:      # hourly: an upgrade waits for no longer
            return False
        self.season_checked = now
        from farm.season import Season

        def work(r):
            d = self.state._day()
            line = Season(r, d, upgrades=bool(self.settings["season_upgrade_on"])).run()
            self.state.save()
            return line
        self._start("season", "sezon: budynki sezonu, Icebloom…", work)
        return True

    def update_chests(self) -> bool:
        """After "Main łupi" (and after the squads went out): food and wood out of the
        Leveled Chests up to the target, never the orange ones (farm/chests.py)."""
        if not getattr(self, "chests_due", False):
            return False
        if self.settings.task_on("gather") and self.schedule.last.get("gather", 0) == float("-inf"):
            return False                      # the squads first: they are what dies
        self.chests_due = False
        from farm import chests, resources
        target = float(self.settings["chests_target_m"] or 0) * 1e6

        def work(r):
            img = r.frame()
            stock = resources.read_bar(r, img) if img is not None and r.scene() in ("BAZA", "MAPA") else {}
            if not stock:
                last = resources.history(days=1 / 24)
                stock = last[-1][1] if last else {}
            if not stock:
                return "skrzynie: nie odczytałam zasobów z paska — nic nie otwieram"
            return chests.Chests(r, target).run(stock)
        self._start("chests", "main łupi: otwieram skrzynie z jedzeniem i drewnem…", work)
        return True

    def busterday_due(self, now: float | None = None) -> bool:
        """Saturday and the shield ends within 2 min (or its end is not known): the look
        that renews it must not wait for the mouse or for a running task (12.12 11:00)."""
        if not self.settings["shield_busterday"] or self.shield_paused():
            return False
        now = time.time() if now is None else now
        if now - self.buster_try < 120 or self._game_day().weekday() != 5:
            return False
        return now >= float(self.state.d.get("shield_until") or 0) - 120

    def update_busterday(self) -> bool:
        """Saturday (game day): keep the 8h shield on from the reset, never wasting one."""
        if not self.settings["shield_busterday"] or self.shield_paused():
            return False
        now = time.time()
        if now - self.buster_try < 120 or self._game_day().weekday() != 5:
            return False
        until = float(self.state.d.get("shield_until") or 0)
        if now < until - 120 and now - self.buster_checked < 3600:
            return False                      # (once an hour a look anyway: the game's timer is the truth)
        self.buster_try = self.buster_checked = now
        from peva.hands.shield import Shield

        def work(r):
            sh = Shield(r)
            used = sh.preventive()
            self._count_shield(r)
            if used:
                new = time.time() + (sh.left if sh.left else 600)
                if not any("tarcza 8h użyta" in x for x in (r.log or [])) and until > time.time():
                    # no new shield: the time can only go down -- a misread (12.12 07:00: "8 h 0 min"
                    # with 2 h 32 min really left) must not push the next look hours too late
                    new = min(new, until)
                self.state.d["shield_until"] = new
                self.state.save()
            return "busterday: tarcza 8h jest" if used else "busterday: tarcza NIE założona — spróbuję za 2 min"
        self._start("busterday", "busterday: pilnuję tarczy 8h…", work)
        return True

    def update_recovery(self) -> bool:
        """Not on the base or the map for a minute (a popup, a menu left open): back to the base."""
        now = time.time()
        if self._scene() in ("BAZA", "MAPA"):
            self.last_base_seen = now
            return False
        if now - self.last_base_seen >= RECONNECT_LOOK_S and now - self.last_reconnect_look >= RECONNECT_LOOK_S \
                and now - self.last_recover >= 30:
            # a lost connection: "Reconnect" at once, not after a minute (it stops every task)
            self.last_reconnect_look = now
            try:
                from peva.eyes.ocr import ocr_words
                from peva.hands.recover import reconnect_button
                img = self.eyes.frame_after(time.monotonic() - 1.0, 0.5)
                if img is not None and reconnect_button(ocr_words(img)) is not None:
                    self.last_recover = now
                    self._start("recover", "zerwane połączenie — klikam Reconnect…", self._recover_work)
                    return True
            except Exception:  # noqa: BLE001 -- only a look
                pass
        if now - self.last_base_seen < RECOVER_AFTER_S or now - self.last_recover < 60:
            return False
        self.recover_times = [t for t in self.recover_times if now - t < 3600]
        if len(self.recover_times) >= RECOVERS_PER_HOUR:
            self.status = "za dużo prób powrotu do bazy w tej godzinie — czekam"
            return False
        self.last_recover = now
        self.recover_times.append(now)
        img = self.eyes.frame_after(time.monotonic() - 1.0, 0.5)
        if img is not None and now - self.last_stuck_shot > 600:
            self.last_stuck_shot = now
            out = ROOT / "diagnostics"
            out.mkdir(exist_ok=True)
            img.save(out / f"stuck_{time.strftime('%Y%m%d_%H%M%S')}.png")
        self._start("recover", "nieznany ekran — wracam do bazy…", self._recover_work)
        return True

    @staticmethod
    def _recover_work(r) -> str:
        from peva.hands.recover import reconnect_button
        shot = r.frame()
        if shot is not None:
            spot = reconnect_button(r.v.ocr_words(shot))       # "Connection error" -> Reconnect
            if spot is not None:
                r.v.click_tab(shot, spot, lambda w, h: True)
                time.sleep(8.0)
                return "błąd połączenia: kliknięto Reconnect"
        return "powrót do bazy: " + ("tak" if r.to_base() else "nie wyszło")

    def update_window_shape(self) -> None:
        """The game window lost its 16:9 shape (after a restart it grows): after 30 s give the
        verified PEva window its calibrated size again (resize only). At most once per 5 min."""
        e = self.eyes
        try:
            img, t = e.pipeline.last_image, e.pipeline.last_image_time
            if img is None or t is None or time.monotonic() - t > 10:
                return
            ok, why = e.calibration.size_matches(img.size)
        except (AttributeError, TypeError):
            return
        now = time.monotonic()
        if ok:
            if self.shape_bad_since is not None:
                self.note(f"okno: proporcje znowu dobre ({img.width}x{img.height})")
            self.shape_bad_since = None
            return
        if self.shape_bad_since is None:
            self.shape_bad_since = now
            return
        if now - self.shape_bad_since < 30 or now - self.shape_fix_at < 300:
            return
        self.shape_fix_at = now
        if e.binding is None or not e.binding_verified():
            return
        e.restore_window_size()
        self.note(f"okno: {why} — przywracam rozmiar okna")

    # -- the view ------------------------------------------------------------------
    def update_view(self) -> None:
        if time.time() - getattr(self, "rss_shown", 0.0) > 60 and hasattr(self, "rss_label"):
            self.rss_shown = time.time()
            try:
                from farm import resources
                d = self.state._day()
                hist = resources.history(days=2)
                got, t = getattr(self.runner, "last_stock", ({}, 0.0))
                if got and len(got) == 4 and (not hist or t > hist[-1][0] + 60):
                    hist = hist + [(t, got)]              # the newest read, even before the diary has it
                text = resources.summary(hist)
                if hist:
                    text += "\npasek odczytany: " + time.strftime("%d.%m %H:%M", time.localtime(hist[-1][0]))
                wh = d.get("warehouse")
                if isinstance(wh, dict) and wh:
                    text += "\nw skrzynkach (magazyn): " + resources.boxes_summary(wh)
                if isinstance(d.get("speedups"), dict) and d["speedups"]:
                    text += "\nprzyspieszenia: " + resources.speedups_summary(d["speedups"])
                if d.get("fuel_now"):
                    text += f"\npaliwo (profil): {int(d['fuel_now']):,}".replace(",", " ")
                self.rss_label.configure(text=text)
            except Exception:  # noqa: BLE001
                pass
        on = self.settings["bot_on"]
        self.switch.configure(text="BOT WŁĄCZONY — wyłącz" if on else "BOT WYŁĄCZONY — włącz",
                              bg=OK if on else BAD, fg="#0b0d10" if on else "#ffffff",
                              activebackground=LINE)
        snap = self.eyes.last_snapshot
        if snap is None:
            self.card_eyes.set("Uruchamianie…", self.eyes.link_message, OFF)
        else:
            text, color = EYE_TEXT.get(snap.status.state, (snap.status.state.name, WARN))
            where = {"BAZA": "baza", "MAPA": "mapa", "CZAT": "czat"}.get(
                snap.scene.label if snap.scene is not None else "", "inny ekran")
            if self.where_text():
                where = f"{where} — {self.where_text()}" if where != "inny ekran" else self.where_text()
            self.card_eyes.set(text, where, color)
        self.card_now.set("Pracuje…" if self.busy else ("Włączony" if on else "Wyłączony"),
                          self.status, WARN if self.busy else (OK if on else OFF))
        g = self._game_day()
        until = float(self.state.d.get("shield_until") or 0)
        if until > time.time():
            left = int(until - time.time())          # a live countdown (operator 09.12)
            sh = f"{left // 3600} h {left % 3600 // 60:02d} min · do {dt.datetime.fromtimestamp(until):%H:%M}"
            color = OK
        else:
            sh, color = "brak / nieznana", MUTED
        rules = [x for x, onx in (("sobota", self.settings["shield_busterday"]),
                                  ("atak", self.settings["shield_on_attack"])) if onx]
        if self.shield_paused():
            rules = ["WSTRZYMANE (main łupi)"]
        sub = "zakłada: " + (", ".join(rules) if rules else "nigdy")
        stock = self.state._day().get("shields") or self.state.d.get("shields_last")
        if isinstance(stock, dict) and stock:
            sub += " · w magazynie: " + ", ".join(f"{k} ×{'?' if v is None else v}" for k, v in stock.items())
            if stock.get("8h") is not None and stock["8h"] <= SHIELDS_LOW:
                sub += " — MAŁO tarcz 8h!"
                color = BAD
        self.card_shield.set(sh, sub, color)
        days = ("poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela")
        extra = {1: " · złote bounty", 2: " · złote trucki", 5: " · busterday", 6: " · bez Furylorda"}
        self.day_label.configure(text=f"konto: {self.box}  ·  " +
                                 tr(f"dzień gry: {days[g.weekday()]} {g:%d.%m}{extra.get(g.weekday(), '')}"))
        d = self.state._day()
        rows = plan.rows(d, self.settings["tasks"], g.weekday(), self.settings["recorded"],
                         self.settings["saga_on"])
        key = [(r.mark, r.label, r.counter, r.note) for r in rows]
        if key != getattr(self, "_plan_cache", None):
            self._plan_cache = key
            self.tree.delete(*self.tree.get_children())
            group = None
            for i, r in enumerate(rows):
                g_ = plan.group_of(r.task)
                if g_ != group:
                    group = g_
                    self.tree.insert("", "end", values=("", group.upper(), "", ""), tags=("group",))
                text, tag = MARK_TEXT[r.mark]
                iid = self.tree.insert("", "end", values=(text, tr(r.label), r.counter, short_note(r.note)),
                                       tags=(tag, "odd" if i % 2 else "even"))
                self._plan_full[iid] = (tr(r.label), tr(r.counter), short_note(r.note), full_note(r.note) if r.note else "")
            self._refit()
        done, total = plan.progress(d, self.settings["tasks"], g.weekday(), self.settings["recorded"],
                                    self.settings["saga_on"])
        self.plan_sum.configure(text=f"{done} z {total} zrobione")
        self.progress.configure(value=100 * done / total if total else 0)
        pu = float(self.settings["shield_pause_until"] or 0)
        self.pause_label.configure(text=(f"bez tarczy do {dt.datetime.fromtimestamp(pu):%H:%M}"
                                         if pu > time.time() else ""))

    def show_log(self) -> None:
        """Today's results (WYNIK lines), newest last."""
        win = tk.Toplevel(self.root, bg=BG)
        win.title("farmLastZ — dziennik dnia")
        txt = tk.Text(win, width=120, height=30, wrap="word", font=(FONT, 9), bg=CARD, fg=TEXT,
                      relief="flat", padx=10, pady=8)
        txt.pack(fill="both", expand=True)
        try:
            lines = [ln.replace("WYNIK: ", "") for ln in
                     (ROOT / "diagnostics" / f"farm_activity{self.tag}_{time.strftime('%Y-%m-%d')}.log")
                     .read_text(encoding="utf-8").splitlines() if "WYNIK:" in ln]
        except OSError:
            lines = ["Dziś jeszcze nic."]
        def line_tr(ln):                       # "17:13:13  <result>": the time stays, the rest translated
            m = re.match(r"(\S+\s+)(.*)$", ln)
            return m.group(1) + tr(m.group(2)) if m else tr(ln)
        txt.insert("1.0", "\n".join(line_tr(ln) for ln in lines[-300:]))
        txt.see("end")
        txt.configure(state="disabled")

    # -- logs ----------------------------------------------------------------------
    def note(self, line: str) -> None:
        try:
            out = ROOT / "diagnostics"
            out.mkdir(exist_ok=True)
            with open(out / f"farm_activity{self.tag}_{time.strftime('%Y-%m-%d')}.log", "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%H:%M:%S')}  WYNIK: {tr(line)}\n")
        except OSError:
            pass

    def log_activity(self) -> None:
        import re
        scene = self._scene() or "nieznany"
        if self.where_text():
            scene = f"{scene} — {self.where_text()}"
        line = f"oczy: {scene} | bot: {'on' if self.settings['bot_on'] else 'off'} | {self.status}"
        line = re.sub(r"\(?\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)? s\)?", "…", line)
        if line == self.last_logged:
            return
        self.last_logged = line
        try:
            out = ROOT / "diagnostics"
            out.mkdir(exist_ok=True)
            with open(out / f"farm_activity{self.tag}_{time.strftime('%Y-%m-%d')}.log", "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%H:%M:%S')}  {tr(line)}\n")
        except OSError:
            pass

    def open_diagnostics(self) -> None:
        path = ROOT / "diagnostics"
        path.mkdir(exist_ok=True)
        if hasattr(os, "startfile"):
            os.startfile(path)  # noqa: S606 - local folder

    # -- recording -------------------------------------------------------------------
    def toggle_recording(self) -> None:
        """You show a routine by hand; each click in the game window is saved (picture
        before it, place, words around). Local only (diagnostics/record_…)."""
        if self.recorder is not None:
            self._stop_recording()
            return
        if os.name != "nt" or self.busy or self._verified_window() is None:
            messagebox.showinfo("farmLastZ", "Bot jest zajęty albo nie widzę okna gry — spróbuj za chwilę.",
                                parent=self.root)
            return
        from peva.eyes.ocr import ocr_words
        from peva.recorder import Recorder, win_mouse, win_wheel_hook
        out = ROOT / "diagnostics" / f"record_{time.strftime('%Y%m%d_%H%M%S')}"
        win = tk.Toplevel(self.root, bg=BG)
        win.title("Nagrywanie")
        win.attributes("-topmost", True)
        label = tk.Label(win, text="Nagrywam… kroków: 0", bg=BG, fg=TEXT, font=(FONT, 10, "bold"))
        label.pack(padx=16, pady=(12, 6))
        tk.Button(win, text="Zakończ nagrywanie", command=self._stop_recording, bg=ACCENT, fg="#0b0d10",
                  relief="flat", padx=12, pady=6).pack(padx=16, pady=(0, 12))
        win.protocol("WM_DELETE_WINDOW", self._stop_recording)
        self.record_window = win

        def on_step(n, step):
            self.root.after(0, lambda: label.winfo_exists() and label.configure(text=f"Nagrywam… kroków: {n}"))
        self.recorder = Recorder(out, self._verified_window, self.eyes.frame_after, ocr_words, win_mouse(),
                                 on_step, wheel=win_wheel_hook)
        self.recorder.begin()
        self._watch_recording()

    def _watch_recording(self) -> None:
        if self.recorder is None:
            return
        if self.recorder.running:
            self.root.after(500, self._watch_recording)
        else:
            self._stop_recording()

    def _stop_recording(self) -> None:
        rec, self.recorder = self.recorder, None
        if rec is None:
            return
        rec.end()
        w = getattr(self, "record_window", None)
        if w is not None and w.winfo_exists():
            w.destroy()
        messagebox.showinfo("Nagrywanie", f"Zapisano kroków: {rec.steps}\n\nFolder: diagnostics/{rec.dir.name}",
                            parent=self.root)

    def close(self) -> None:
        self.closed = True
        try:
            if getattr(self, "_tick_id", None):
                self.root.after_cancel(self._tick_id)
        except tk.TclError:
            pass
        try:
            self.eyes.close()
        except tk.TclError:
            pass
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()
