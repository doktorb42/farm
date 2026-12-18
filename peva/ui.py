"""PEva V2: read-only Tk GUI; no buttons can control Last Z.

The panel only DISPLAYS what EyePipeline decided. Discovery/verification,
WGC capture and the OCR worker are wired here; all decisions about whether
pixels may be trusted live in peva.eyes.pipeline / peva.eyes.state.
"""
from __future__ import annotations

import shutil
import queue
import threading
import time
from collections import deque
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from PIL import Image, ImageTk

from peva.config import Config
from peva.eyes.chat_memory import ChatTimeline, NickMemory
from peva.eyes.metrics import LatencyStats, ProcessMonitor
from peva.eyes.ocr import available_languages, ocr_best, ocr_bubbles, pick_language
from peva.eyes.pipeline import EyePipeline, FrameView
from peva.eyes.processing import OcrScheduler, accept_ocr_result
from peva.eyes.state import STATE_TEXT, EyeState, LinkStatus
from peva.eyes.vision import EyeCalibration, Rect, load_calibration, save_calibration
from peva.windows.capture import WindowCaptureReader
from peva.windows.capture_health import describe_capture
from peva.windows.discovery import (WindowActivity, WindowAmbiguous, WindowNotFound,
                                    WindowNotVerified, WindowsWindowReader, choose_target)
from peva.windows.sandboxie import SandboxieReader, SandboxieUnavailable

def seed_calibration(path: Path) -> bool:
    """A fresh copy of the project has no eye_calibration.json: start from the shared
    eye_calibration.default.json (made for the 1280x720 game window). Never overwrites."""
    default = path.with_name("eye_calibration.default.json")
    if path.exists() or not default.exists():
        return False
    try:
        shutil.copyfile(default, path)
    except OSError:
        return False
    return True


SELECT_OPTIONS = {
    "Baza — statyczna ikona": "BAZA",
    "Mapa — statyczna ikona": "MAPA",
    "Czat — stały nagłówek/ikona": "CZAT",
    "Czat — pasek zakładek (Duel…Private Chat)": "TABS",
    "Czat — przełącznik Private/Group Chat": "SUBTABS",
    "Czat — wskaźnik (czerwona kropka)": "BADGE",
    "Czat — obszar TEKSTU": "TEXT",
}

STATE_COLORS = {
    EyeState.READY: "#1b7f3b",
    EyeState.UNRECOGNIZED: "#a66a00",
    EyeState.CALIBRATION_REQUIRED: "#a66a00",
}


def channel_for(location: str | None, reads) -> str | None:
    """Timeline channel of one screen. Each Private Chat conversation is its
    own channel ("Private Chat · NAME"); a private screen where the other
    person is unknown or not unique is not filed at all (never mixed)."""
    if not location or location == "—":
        return None
    if location != "Private Chat":
        return location
    from peva.eyes.chat_memory import private_partner
    nick = private_partner(reads)
    if nick is None:
        return None
    import re
    name = re.sub(r"^\s*(?:\S*?\d+\s+)?(?:\[[^\]]*\]\s*)?", "", nick, count=1).strip() or nick
    return f"Private Chat · {name}"


class PlayerWindow:
    def __init__(self, config: Config, dpi_mode: str = "?", master: tk.Misc | None = None) -> None:
        """Standalone (own Tk) or as the "Diagnostyka oczu" window of the main
        panel (`master`): then closing only HIDES it - the eyes keep working."""
        self.config = config
        self.dpi_mode = dpi_mode
        self.embedded = master is not None
        self.root = tk.Toplevel(master) if master is not None else tk.Tk()
        self.root.title("PEva V2 — Diagnostyka oczu (tylko obserwacja)")
        # fit the panel to the screen (laptops, 125-150 % scaling): never
        # larger than the work area, so nothing at the bottom is cut off
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"{min(1320, sw - 60)}x{min(860, sh - 110)}+20+10")
        self.root.minsize(min(820, sw - 60), min(560, sh - 110))
        self.root.protocol("WM_DELETE_WINDOW", self.root.withdraw if self.embedded else self.close)
        self.active = True
        self.closed = False
        self.reader: WindowsWindowReader | None = None
        self.bridge: SandboxieReader | None = None
        self.binding = None
        self.capture: WindowCaptureReader | None = None
        self.generation = 0
        self.retry_after = 0.0
        self.link = LinkStatus.NO_WINDOW
        self.link_message = "Rozruch..."
        self.last_notice = None
        self.image_photo = None
        self.shown_frame_time = None
        self.latest_activity = WindowActivity(False, False, False)
        self.last_snapshot = None
        self.ocr_results: queue.Queue = queue.Queue()
        self.ocr_context: dict[int, dict] = {}
        # RAM only, for this session: what PEva has seen in chat
        self.nicks = NickMemory()
        self.timeline = ChatTimeline()
        # last screen reads, RAM only; written to disk ONLY by the operator's
        # "Zapisz wynik OCR" (to diagnose how the timeline was built)
        self.read_log: deque = deque(maxlen=60)
        self.last_reads: tuple | None = None
        self.ocr_pending_since: float | None = None
        self.last_auto_read = 0.0      # (location, BubbleReads, when) of the newest screen read
        self.last_ocr: dict | None = None
        self.ocr_latency = LatencyStats()
        self.process = ProcessMonitor()
        self.calibration_path = Path(__file__).resolve().parent.parent / "eye_calibration.json"
        self.calibration_error = ""
        seed_calibration(self.calibration_path)
        try:
            calibration = load_calibration(self.calibration_path)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            # Do not process untrusted/broken calibration as if it were correct.
            calibration = EyeCalibration()
            self.calibration_error = f"Kalibracja nieczytelna: {exc}"
        if calibration.notice:
            self.calibration_error = calibration.notice
        self.calibration = calibration
        self.pipeline = EyePipeline(calibration, stale_after=config.stale_after_ms / 1000.0,
                                    analysis_interval=config.analysis_interval_ms / 1000.0)
        self.ocr = OcrScheduler(min_interval=config.ocr_min_interval_ms / 1000.0)
        self.ocr_installed = available_languages()
        wanted = config.ocr_fallback_languages
        main_key = config.ocr_language.split("-")[0].lower()
        # "en" and "en-GB" are the same language: never retry with it
        pool = self.ocr_installed if "auto" in wanted else list(wanted)
        self.ocr_fallbacks = tuple(l for l in pool if l.split("-")[0].lower() != main_key)[:4]  # bound the cost
        self.selection_armed = False
        self.drag_start = None
        self.display_rect = (0, 0, 1, 1)
        self.was_minimized = False
        self.last_restart_at = -1e9
        self.capture_restarts = 0
        self.black_band_since: float | None = None
        self._after: dict[str, str] = {}
        self._build()
        self._later("preview", 200, self.update_preview)
        self._later("discover", 200, self.discover)

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        header = ttk.Frame(self.root, padding=(10, 5))
        header.pack(fill="x")
        ttk.Label(header, text="PEva V2 — Oczy", font=("Segoe UI", 14, "bold")).pack(side="left")
        ttk.Button(header, text="Połącz ponownie", command=self.reconnect).pack(side="right", padx=(8, 0))
        self.pause_button = ttk.Button(header, text="Zatrzymaj obserwację", command=self.toggle_pause)
        self.pause_button.pack(side="right")

        self.state_var = tk.StringVar(value="STAN: —")
        self.state_label = tk.Label(self.root, textvariable=self.state_var, anchor="w",
                                    font=("Segoe UI", 11, "bold"), fg="#ffffff", bg="#8a1c1c",
                                    padx=10, pady=2)
        self.state_label.pack(fill="x", padx=10)
        self.status = tk.StringVar(value="Rozruch...")
        self.info = tk.StringVar(value=f"SAFE / tylko odczyt | Sandboxie: {self.config.sandbox_name} | DPI: {self.dpi_mode}")
        ttk.Label(self.root, textvariable=self.status, padding=(12, 1), font=("Segoe UI", 10, "bold")).pack(anchor="w")
        ttk.Label(self.root, textvariable=self.info, padding=(12, 0)).pack(anchor="w")

        # Footer FIRST (side=bottom): it must stay visible however small the
        # window is; long lines wrap to the window width instead of being cut.
        self.metrics = tk.StringVar(value="WGC: czekam na klatkę | bez sterowania")
        self.metrics2 = tk.StringVar(value="")
        self.footer_labels = [
            ttk.Label(self.root, textvariable=self.metrics2, padding=(9, 0, 9, 4), font=("Segoe UI", 8)),
            ttk.Label(self.root, textvariable=self.metrics, padding=(9, 1), font=("Segoe UI", 8)),
        ]
        for lbl in self.footer_labels:
            lbl.pack(side="bottom", anchor="w", fill="x")
        self.root.bind("<Configure>", self._wrap_footer, add="+")

        body = ttk.Panedwindow(self.root, orient="horizontal")
        body.pack(fill="both", expand=True, padx=8, pady=4)
        canvas_frame = ttk.Frame(body)
        side_outer = ttk.Frame(body, width=340)
        body.add(canvas_frame, weight=4)
        body.add(side_outer, weight=1)
        # the right column scrolls instead of pushing anything off-screen
        side_canvas = tk.Canvas(side_outer, highlightthickness=0, width=330)
        side_scroll = ttk.Scrollbar(side_outer, orient="vertical", command=side_canvas.yview)
        side_canvas.configure(yscrollcommand=side_scroll.set)
        side_scroll.pack(side="right", fill="y")
        side_canvas.pack(side="left", fill="both", expand=True)
        side = ttk.Frame(side_canvas)
        side_window = side_canvas.create_window((0, 0), window=side, anchor="nw")
        side.bind("<Configure>", lambda _e: side_canvas.configure(scrollregion=side_canvas.bbox("all")))
        side_canvas.bind("<Configure>", lambda e: side_canvas.itemconfigure(side_window, width=e.width))

        def _wheel(event, c=side_canvas):
            if c.winfo_height() < side.winfo_reqheight():
                c.yview_scroll(-1 if event.delta > 0 else 1, "units")
        side_canvas.bind("<Enter>", lambda _e: side_canvas.bind_all("<MouseWheel>", _wheel))
        side_canvas.bind("<Leave>", lambda _e: side_canvas.unbind_all("<MouseWheel>"))
        self.side_canvas = side_canvas

        self.canvas = tk.Canvas(canvas_frame, background="#151a23", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _e: setattr(self, "shown_frame_time", None))
        self.canvas.bind("<ButtonPress-1>", self.on_drag_start)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_drag_end)
        self.canvas.create_text(400, 200, text="Oczekiwanie na obraz PEvy", fill="#aab8ca",
                                font=("Segoe UI", 16), tags="message")

        panel = ttk.LabelFrame(side, text="Kalibracja Oczu — na obrazie PEvy", padding=9)
        panel.pack(fill="x", pady=(0, 8))
        ttk.Label(panel, text="Wybierz element, potem zaznacz go myszą\nna podglądzie gry:",
                  wraplength=300).pack(anchor="w", pady=(0, 7))
        try:
            from farm.i18n import tr as _tr
        except ImportError:                       # (the eyes alone, without the farm)
            def _tr(t):
                return t
        self.select_names = {_tr(k): k for k in SELECT_OPTIONS}     # shown (maybe English) -> key
        self.select_kind = tk.StringVar()
        self.select_kind._raw = True             # a choice the code reads back: never translated
        self.select_kind.set(list(self.select_names)[0])
        ttk.Combobox(panel, textvariable=self.select_kind, values=list(self.select_names),
                     state="readonly", width=35).pack(fill="x")
        ttk.Button(panel, text="Zaznacz obszar na podglądzie", command=self.arm_selection).pack(fill="x", pady=(7, 3))
        ttk.Label(panel, text="Wzorce ekranu: małe, stałe ikony (nie tekst, nie liczniki).\n"
                              "Każdy wzorzec jest od razu sprawdzany, czy odróżnia ekran.",
                  wraplength=310, foreground="#555").pack(anchor="w")
        size_row = ttk.Frame(panel)
        size_row.pack(fill="x", pady=(6, 0))
        fixed = self.config.fixed_client_size
        label = (f"Zmniejsz okno PEvy (~{fixed[0]} px szer.)" if fixed
                 else "Przywróć rozmiar okna PEvy")
        ttk.Button(size_row, text=label,
                   command=self.restore_window_size).pack(side="left", fill="x", expand=True)
        ttk.Button(size_row, text="Wyczyść kalibrację",
                   command=self.clear_calibration).pack(side="left", padx=(6, 0))
        ttk.Button(panel, text="Zapisz klatkę diagnostyczną (lokalnie, na żądanie)",
                   command=self.save_diagnostic_frame).pack(fill="x", pady=(6, 0))
        self.calibration_status = tk.StringVar(value=self.calibration_summary())
        ttk.Label(panel, textvariable=self.calibration_status, wraplength=310, foreground="#225588").pack(anchor="w", pady=(8, 0))
        if self.calibration_error:
            self.calibration_status.set(self.calibration_error)

        vision_panel = ttk.LabelFrame(side, text="Obserwacja (tylko odczyt)", padding=9)
        vision_panel.pack(fill="x", pady=(0, 8))
        self.screen_status = tk.StringVar(value="Ekran: —")
        self.change_status = tk.StringVar(value="Tekst: —")
        self.badge_status = tk.StringVar(value="Kropka: —")
        self.chat_status = tk.StringVar(value="PEva w czacie: —")
        self.bubble_status = tk.StringVar(value="Dymki: —")
        self.timeline_status = tk.StringVar(value="Oś czasu: pusta (tylko w pamięci, do zamknięcia panelu)")
        for var in (self.screen_status, self.chat_status, self.bubble_status, self.timeline_status,
                    self.change_status, self.badge_status):
            ttk.Label(vision_panel, textvariable=var, wraplength=310).pack(anchor="w", pady=(0, 4))

        text_panel = ttk.LabelFrame(side, text="Surowy OCR — bez przypisywania autora", padding=9)
        text_panel.pack(fill="both", expand=True)
        ttk.Label(text_panel, text="Tekst może zawierać pomyłki OCR. Bez zapisu\nna dysk, bez wysyłania i bez pamięci osób.",
                  wraplength=310).pack(anchor="w")
        self.auto_ocr = tk.BooleanVar(value=True)
        ttk.Checkbutton(text_panel, text="OCR po zmianie i ustabilizowaniu obszaru",
                        variable=self.auto_ocr).pack(anchor="w", pady=3)
        ttk.Button(text_panel, text="Przeczytaj wskazany obszar TERAZ", command=self.manual_ocr).pack(fill="x")
        installed = ", ".join(self.ocr_installed) or "nie wykryto"
        self.ocr_status = tk.StringVar(value=f"OCR: język '{self.config.ocr_language}', zapasowe: "
                                             f"{', '.join(self.ocr_fallbacks) or 'brak'} | pakiety Windows: {installed}")
        ttk.Label(text_panel, textvariable=self.ocr_status, wraplength=310, foreground="#225588").pack(anchor="w", pady=4)
        text_frame = ttk.Frame(text_panel)
        text_frame.pack(fill="both", expand=True, pady=(0, 5))
        self.ocr_text = tk.Text(text_frame, wrap="word", width=36, height=8, state="disabled", font=("Consolas", 9))
        scroll = ttk.Scrollbar(text_frame, orient="vertical", command=self.ocr_text.yview)
        self.ocr_text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.ocr_text.pack(fill="both", expand=True)
        ttk.Button(text_panel, text="Wyczyść tekst z panelu", command=lambda: self.set_ocr_text("")).pack(fill="x")
        ttk.Button(text_panel, text="Zapisz wynik OCR (diagnostyka, lokalnie)",
                   command=self.save_ocr_diagnostics).pack(fill="x", pady=(4, 0))

    def _read_log_lines(self, channel: str) -> list[str]:
        out = []
        for stamp, chan, pos, reads, (new, upd) in self.read_log:
            if chan != channel:
                continue
            where = "?" if pos is None else f"{pos[1]:.0f} (widok {pos[0]})"
            out.append(f"-- {stamp} przewinięcie={where} nowe={new} znane={upd}")
            for r in reads:
                cut = f" ~{r.cut}" if r.cut else ""
                kind = " #obrazek" if r.kind == "image" else ""
                out.append(f"   [{r.side}{kind}{cut}] {r.nick or '?'}: {r.body}")
        return out or ["(brak)"]

    def _wrap_footer(self, event=None) -> None:
        if event is not None and event.widget is not self.root:
            return
        width = max(300, self.root.winfo_width() - 24)
        for lbl in getattr(self, "footer_labels", ()):
            lbl.configure(wraplength=width)

    def _later(self, name: str, ms: int, fn) -> None:
        if self.closed:
            return
        old = self._after.get(name)
        if old is not None:
            try:
                self.root.after_cancel(old)     # keep exactly one chain per loop
            except tk.TclError:
                pass
        self._after[name] = self.root.after(ms, fn)

    def calibration_summary(self) -> str:
        marks = ", ".join(sorted(self.calibration.landmarks)) or "brak"
        def region(r):
            if r is None:
                return "nie"
            return "tak" + (f" ({r.scene})" if r.scene else "")
        size = self.calibration.content_size
        locked = f"{size[0]}x{size[1]}" if size else "jeszcze nie ustalony (ustali go pierwszy wzorzec)"
        tabs = ("zakładki" if self.calibration.chat_tabs else "") + \
               (" + Private/Group" if self.calibration.chat_subtabs else "")
        return (f"Wzorce: {marks} | Kropka: {region(self.calibration.badge)} | "
                f"Tekst: {region(self.calibration.chat_text)} | Czat: {tabs or 'brak'}\nStały rozmiar obrazu gry: {locked}")

    def message(self, value: str) -> None:
        if value != self.last_notice:
            self.last_notice = value
            self.status.set(value)

    # ------------------------------------------------------ binding/capture
    def ensure_reader(self) -> bool:
        try:
            if self.bridge is None:
                self.bridge = SandboxieReader(self.config.sandboxie_dll_path)
            if self.reader is None:
                self.reader = WindowsWindowReader()
            return True
        except (SandboxieUnavailable, RuntimeError, OSError) as exc:
            self.link = LinkStatus.SANDBOX_ERROR
            self.message(f"Brak weryfikacji piaskownicy: {exc}")
            return False

    def binding_verified(self) -> bool:
        if not (self.binding and self.reader and self.bridge):
            return False
        return self.reader.verify_live(self.binding, self.config.sandbox_name, self.bridge.box_for_pid)

    def _geometry(self, hwnd: int):
        reader = self.reader
        geometry = reader.geometry(hwnd) if reader else None
        return (geometry.window, geometry.client) if geometry else None

    def _new_capture(self, binding) -> WindowCaptureReader:
        return WindowCaptureReader(binding.hwnd, self.generation,
                                   (self.config.preview_width, self.config.preview_height),
                                   self.config.minimum_capture_interval_ms,
                                   geometry_provider=self._geometry,
                                   settle_seconds=self.config.settle_after_change_ms / 1000.0)

    def frame_after(self, after: float, timeout: float = 3.0):
        """Full-res client picture captured after monotonic `after` (for the
        hands' checks), or None. Safe to call from a worker thread."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            cap = self.capture
            p = cap.get_latest() if cap else None
            if (p is not None and p.analysis_image is not None and p.sampled_at > after
                    and p.crop_mode in ("client", "client-scaled")):
                return p.analysis_image
            time.sleep(0.05)
        return None

    def restart_capture(self, reason: str) -> None:
        """Same verified window, fresh WGC session (what 'Zatrzymaj' +
        'Wznów' did by hand). Fixes the black band after minimise/restore."""
        now = time.monotonic()
        if now - self.last_restart_at < 5.0:
            return                                     # never loop restarts
        binding = self.binding
        if not (binding and self.binding_verified()):
            return
        self.last_restart_at = now
        if self.capture:
            self.capture.stop()
            self.capture = None
        self.generation += 1
        self.pipeline.reset(self.generation)
        self.ocr.reset()
        self.black_band_since = None
        capture = self._new_capture(binding)
        try:
            capture.start()
        except RuntimeError as exc:
            self.forget_capture()
            self.link = LinkStatus.LOST
            self.message(f"Restart przechwytywania nieudany: {exc}")
            return
        self.capture = capture
        self.capture_restarts += 1
        self.message(f"Przechwytywanie uruchomione ponownie ({reason}).")

    def forget_capture(self) -> None:
        self.black_band_since = None
        self.generation += 1
        if self.capture:
            self.capture.stop()
            self.capture = None
        self.binding = None
        self.pipeline.reset(self.generation)
        self.ocr.reset()
        self.selection_armed = False
        self.image_photo = None
        self.shown_frame_time = None
        self.canvas.delete("preview", "selection", "stale", "layout")

    def reconnect(self) -> None:
        self.forget_capture()
        self.retry_after = 0.0
        self.active = True
        self.link = LinkStatus.NO_WINDOW
        self.pause_button.configure(text="Zatrzymaj obserwację")
        self.message("Ponowne sprawdzanie okna PEvy...")

    def toggle_pause(self) -> None:
        self.active = not self.active
        if not self.active:
            self.forget_capture()
            self.link = LinkStatus.PAUSED
            self.message("Obserwacja zatrzymana — SAFE")
            self.pause_button.configure(text="Wznów obserwację")
        else:
            self.retry_after = 0.0
            self.link = LinkStatus.NO_WINDOW
            self.pause_button.configure(text="Zatrzymaj obserwację")
            self.message("Wyszukiwanie okna PEvy...")

    def discover(self) -> None:
        if self.closed:
            return
        try:
            if not self.active or not self.ensure_reader():
                return
            if self.capture and self.binding:
                if self.binding_verified() and self.capture.running:
                    return
                err = self.capture.error
                self.forget_capture()
                self.link = LinkStatus.LOST
                self.message("Utracono okno PEvy lub WGC. Odczyt wstrzymany do weryfikacji... " + err)
            if time.monotonic() < self.retry_after:
                return
            windows = self.reader.enumerate_windows()
            binding = choose_target(windows, self.config.sandbox_name, self.bridge.box_for_pid)
            if not self.reader.verify_live(binding, self.config.sandbox_name, self.bridge.box_for_pid):
                raise WindowNotFound("Okno zmieniło tożsamość przed startem przechwytywania")
            self.generation += 1
            self.pipeline.reset(self.generation)
            capture = self._new_capture(binding)
            self.binding = binding
            self.link = LinkStatus.OK
            try:
                capture.start()
            except RuntimeError as exc:
                self.capture = None
                self.binding = None
                self.link = LinkStatus.LOST
                raise exc
            self.capture = capture
            self.message(f"PID {binding.pid} / HWND {binding.hwnd}: czekam na obraz PEvy...")
            self.info.set(f"SAFE / tylko odczyt | {binding.executable_path} | DPI: {self.dpi_mode}")
        except WindowAmbiguous as exc:
            self.link = LinkStatus.AMBIGUOUS
            self.message(str(exc))
            self.retry_after = time.monotonic() + 2.0
        except (WindowNotFound, WindowNotVerified) as exc:
            self.link = LinkStatus.NO_WINDOW
            self.message(str(exc))
            self.retry_after = time.monotonic() + 2.0
        except (RuntimeError, OSError) as exc:
            if self.capture is None:
                self.link = LinkStatus.NO_WINDOW      # never stay "OK" after an error
            self.message(f"{type(exc).__name__}: {exc}")
            self.retry_after = time.monotonic() + 2.0
        finally:
            self._later("discover", self.config.discovery_interval_ms, self.discover)

    # ------------------------------------------------------------ main loop
    def update_preview(self) -> None:
        if self.closed:
            return
        try:
            self.poll_ocr()
            now = time.monotonic()
            verified = False
            frame = None
            preview = None
            health = None
            if self.active and self.capture and self.binding:
                verified = self.binding_verified()
                if not verified:
                    self.forget_capture()
                    self.link = LinkStatus.LOST
                    self.message("Utracono bezpieczne przypisanie konta — SAFE")
                else:
                    self.latest_activity = self.reader.activity_for_hwnd(self.binding.hwnd)
                    restored = self.was_minimized and not self.latest_activity.minimized
                    self.was_minimized = self.latest_activity.minimized
                    stats = self.capture.get_statistics()
                    # A persistent black band at the bottom (not just the 1 s
                    # after restore) means the WGC session is stale -> restart.
                    if stats.black_band_rows >= 6 and not stats.settling:
                        if self.black_band_since is None:
                            self.black_band_since = now
                    else:
                        self.black_band_since = None
                    band_stuck = self.black_band_since is not None and now - self.black_band_since > 1.5
                    if restored or band_stuck:
                        self.restart_capture("przywrócono okno" if restored else "czarny pas na dole obrazu")
                        stats = self.capture.get_statistics() if self.capture else stats
                    health = describe_capture(stats, self.latest_activity, now,
                                              self.config.stale_after_ms / 1000.0)
                    preview = self.capture.get_latest() if self.capture else None
                    if preview and preview.analysis_image is not None:
                        frame = FrameView(preview.analysis_image, preview.sampled_at, preview.session,
                                          preview.crop_mode in ("client", "client-scaled"),
                                          preview.client_size)
            link = self.link if self.active else LinkStatus.PAUSED
            snap = self.pipeline.tick(
                now=now, link=link, binding_verified=verified,
                capture_running=bool(self.capture and self.capture.running),
                capture_error=self.capture.error if self.capture else "",
                minimized=self.latest_activity.minimized if self.binding else False,
                frame=frame)
            self.last_snapshot = snap
            if snap.size_adopted:
                try:
                    save_calibration(self.calibration_path, self.calibration)
                    self.calibration_status.set("Zablokowano stały rozmiar z obecnego okna. " +
                                                self.calibration_summary())
                except OSError as exc:
                    self.calibration_status.set(f"Nie zapisano rozmiaru: {exc}")
            self.render_state(snap)
            if preview is not None and snap.status.analysis_allowed:
                if preview.sampled_at != self.shown_frame_time:
                    self.shown_frame_time = preview.sampled_at
                    self.show_image(preview.image)
                self.canvas.delete("stale")
            elif self.image_photo is not None:
                self.mark_stale(STATE_TEXT[snap.status.state])
            self.auto_read(snap, now)
            self.render_metrics(snap, health, preview, now)
            if self.binding and verified:
                self.message(f"PID {self.binding.pid} / HWND {self.binding.hwnd} / "
                             f"{self.config.sandbox_name}: {health.state if health else '—'}")
        except (tk.TclError, RuntimeError, OSError, ValueError) as exc:
            self.message(f"Błąd podglądu: {type(exc).__name__}: {exc}")
        finally:
            self._later("preview", self.config.preview_interval_ms, self.update_preview)

    def render_state(self, snap) -> None:
        st = snap.status
        self.state_var.set(f"STAN: {st.state.value} — {STATE_TEXT[st.state]} ({st.reason})")
        self.state_label.configure(bg=STATE_COLORS.get(st.state, "#8a1c1c"))
        if snap.scene is not None and st.analysis_allowed:
            scores = ", ".join(f"{k} {v:.2f}" for k, v in snap.scene.scores.items())
            self.screen_status.set(f"Ekran: {snap.scene.label} ({snap.scene.score:.2f}) — "
                                   f"{snap.scene.details}" + (f"\n[{scores}]" if scores else ""))
        elif st.analysis_allowed:
            self.screen_status.set("Ekran: " + ("wymagana kalibracja" if not self.calibration.ready else "analiza..."))
        else:
            self.screen_status.set("Ekran: brak aktualnych danych — analiza zatrzymana")
        if snap.chat_location is not None:
            self.chat_status.set("PEva w czacie: " + snap.chat_location.text())
        elif snap.scene is not None and snap.scene.label == "CZAT" and not self.calibration.chat_tabs:
            self.chat_status.set("PEva w czacie: zaznacz pasek zakładek czatu")
        else:
            self.chat_status.set("PEva w czacie: — (czat nie jest otwarty)")
        lay = snap.chat_layout
        if lay is not None:
            mine = sum(1 for b in lay.bubbles if b.side == "self")
            self.bubble_status.set(f"Dymki: {len(lay.bubbles)} (PEva {mine}, rozmówcy "
                                   f"{len(lay.bubbles) - mine}), daty {len(lay.times)}")
        else:
            self.bubble_status.set("Dymki: — (tylko w rozmowie: World, Alliance, Duel, otwarta rozmowa prywatna)")
        self.draw_layout(lay, snap.layout_rect)
        if snap.badge is not None:
            self.badge_status.set("Kropka: " + ("MOŻLIWY czerwony sygnał" if snap.badge.potential_red_signal
                                                else "brak czerwonego sygnału") +
                                  f" ({snap.badge.red_fraction * 100:.1f}% pikseli) — to NIE jest pewna wiadomość")
        else:
            self.badge_status.set("Kropka: nieoceniana" + (f" — {snap.badge_note}" if snap.badge_note else ""))
        if snap.text_change is not None:
            tc = snap.text_change
            self.change_status.set(f"Tekst: {tc.phase.value} | zmiana {tc.changed_fraction * 100:.0f}% | "
                                   f"ruch {tc.motion_fraction * 100:.0f}% | dynamiczne {tc.dynamic_fraction * 100:.0f}%")
        else:
            self.change_status.set("Tekst: nieoceniany" + (f" — {snap.text_note}" if snap.text_note else ""))

    def render_metrics(self, snap, health, preview, now: float) -> None:
        usage = self.process.sample()
        cpu = "—" if usage.cpu_percent_one_core is None else f"{usage.cpu_percent_one_core:.0f}% rdzenia ({usage.cpu_percent_total:.1f}% CPU)"
        ram = "—" if usage.rss_mb is None else f"{usage.rss_mb:.0f} MB"
        m = snap.metrics
        size = f"{preview.width}x{preview.height}" if preview else "—"
        self.metrics.set((health.state + " | " + health.details) if health else
                         "WGC: brak aktywnego przechwytywania | SAFE, tylko odczyt")
        age = "—" if snap.frame_age is None else f"{snap.frame_age:.1f}s"
        self.metrics2.set(
            f"Klatki przyjęte {m['accepted_fps']}/s | analiza {m['analysis_fps']}/s ({m['analysis_ms']}, scena {m['scene_ms']}) | "
            f"wiek klatki {age} | obraz {size} | OCR: {self.ocr.runs} uruchomień, {self.ocr.rejected} odrzuconych, "
            f"{self.ocr_latency.text()} | restarty WGC: {self.capture_restarts} | PEva: CPU {cpu}, RAM {ram}")

    def show_image(self, image: Image.Image) -> None:
        w = max(1, self.canvas.winfo_width())
        h = max(1, self.canvas.winfo_height())
        fitted = image.copy()
        fitted.thumbnail((w, h))
        self.image_photo = ImageTk.PhotoImage(fitted)
        left = (w - fitted.width) // 2
        top = (h - fitted.height) // 2
        self.display_rect = (left, top, fitted.width, fitted.height)
        self.canvas.delete("preview", "message")
        self.canvas.create_image(left, top, anchor="nw", image=self.image_photo, tags="preview")
        self.canvas.tag_lower("preview")

    def draw_layout(self, lay, area=None) -> None:
        """Overlay detected bubbles on the preview: green = PEva, orange =
        other player, blue = name line, grey = time. Display only."""
        self.canvas.delete("layout")
        if lay is None or area is None or self.image_photo is None:
            return
        left, top, width, height = self.display_rect
        rw, rh = lay.size
        r = area

        def to_canvas(b):
            x0 = left + (r.x + b.x / rw * r.w) * width
            y0 = top + (r.y + b.y / rh * r.h) * height
            x1 = left + (r.x + (b.x + b.w) / rw * r.w) * width
            y1 = top + (r.y + (b.y + b.h) / rh * r.h) * height
            return x0, y0, x1, y1
        for b in lay.bubbles:
            colour = ("#aaaaaa" if b.kind == "system" else "#2ecc40" if b.side == "self" else "#ff851b")
            self.canvas.create_rectangle(*to_canvas(b.box), outline=colour, width=2, tags="layout")
            if b.name_box is not None:
                self.canvas.create_rectangle(*to_canvas(b.name_box), outline="#0074d9", width=1, tags="layout")
        for t in lay.times:
            self.canvas.create_rectangle(*to_canvas(t), outline="#aaaaaa", width=1, tags="layout")

    def mark_stale(self, text: str) -> None:
        """Never let an old frame look current."""
        if self.canvas.find_withtag("stale"):
            return
        left, top, width, height = self.display_rect
        self.canvas.create_rectangle(left, top, left + width, top + height, fill="#000000",
                                     stipple="gray50", outline="", tags="stale")
        self.canvas.create_text(left + width // 2, top + height // 2, text="NIEAKTUALNE\n" + text,
                                fill="#ff6b6b", font=("Segoe UI", 18, "bold"), justify="center", tags="stale")

    # ------------------------------------------------------------------ OCR
    REREAD_CHAT_S = 5.0     # an open chat is re-read at least this often (new messages)

    def auto_read(self, snap, now: float) -> None:
        """Automatic OCR. A wanted read is KEPT until it can really start
        (OCR busy, rate limit, tab still switching) instead of being lost,
        and an open chat view is re-read every few seconds anyway, so a new
        message is never missed because one change event was skipped."""
        if not self.auto_ocr.get():
            self.ocr_pending_since = None
            return
        if snap.ocr_wanted and self.ocr_pending_since is None:
            self.ocr_pending_since = now
        in_chat = snap.status.ready and snap.chat_layout is not None and snap.chat_location is not None
        if in_chat and self.ocr_pending_since is None and now - self.last_auto_read >= self.REREAD_CHAT_S:
            self.ocr_pending_since = now
        if self.ocr_pending_since is not None and now - self.ocr_pending_since > 20.0:
            self.ocr_pending_since = None          # the screen it was for is long gone
        if self.ocr_pending_since is not None and self.request_ocr(now, "auto"):
            self.ocr_pending_since = None
            self.last_auto_read = now

    def request_ocr(self, now: float, kind: str) -> bool:
        snap = self.last_snapshot
        if snap is None or not snap.status.analysis_allowed or not self.binding:
            self.ocr_status.set("Odmowa OCR: brak świeżej, zweryfikowanej klatki PEvy")
            return False
        if kind == "auto" and not snap.status.ready:
            return False
        if kind == "auto" and not self.pipeline.location_stable(now):
            return False              # tab/conversation just switched: wait until it settles
        ok, why = self.ocr.can_start(now, kind)
        if not ok:
            if kind == "manual":
                self.ocr_status.set(f"Pomijam: {why}")
            return False
        crop, why = self.pipeline.text_crop_for_ocr(now)
        if crop is None:
            self.ocr_status.set(f"Odmowa OCR: {why}")
            return False
        items = self.pipeline.bubble_crops(now)      # per-bubble OCR when bubbles are known
        job = self.ocr.start(self.generation, self.binding.hwnd, now, kind)
        # RAM only: kept so the operator can save THIS read for diagnosis
        snap = self.last_snapshot
        self.ocr_context[job.job_id] = {
            "image": self.pipeline.last_image,
            "layout": snap.chat_layout if snap else None,
            "layout_rect": snap.layout_rect if snap else None,
            "text_rect": self.calibration.chat_text.rect if self.calibration.chat_text else None,
            "location": snap.chat_location.text() if snap and snap.chat_location else "—",
            "scene": snap.scene.label if snap and snap.scene else "—",
            "kind": kind, "bubbles": len(items),
            "scroll_pos": snap.scroll_pos if snap else None,
        }
        while len(self.ocr_context) > 4:
            self.ocr_context.pop(next(iter(self.ocr_context)))
        self.ocr_status.set("Rozpoznawanie tekstu lokalnie" + (f" ({len(items)} dymków)..." if items else "..."))
        location = snap.chat_location.text() if snap and snap.chat_location else None
        language = pick_language(location, self.config.ocr_language,
                                 self.config.ocr_channel_languages, self.ocr_installed)
        lang_key = language.split("-")[0].lower()
        fallbacks = tuple(dict.fromkeys(l for l in (self.config.ocr_language, *self.ocr_fallbacks)
                                        if l.split("-")[0].lower() != lang_key))

        def worker() -> None:
            out = (ocr_bubbles(items, language, fallbacks, self.nicks) if items
                   else ocr_best(crop, language, fallbacks))
            self.ocr_results.put((job, out))

        threading.Thread(target=worker, daemon=True, name="PEvaV2-OCR").start()
        return True

    def manual_ocr(self) -> None:
        self.request_ocr(time.monotonic(), kind="manual")

    def poll_ocr(self) -> None:
        while True:
            try:
                job, output = self.ocr_results.get_nowait()
            except queue.Empty:
                break
            snap = self.last_snapshot
            accepted = bool(self.binding) and accept_ocr_result(
                job, generation=self.generation, hwnd=self.binding.hwnd if self.binding else -1,
                active=self.active and not self.latest_activity.minimized,
                binding_verified=bool(snap and snap.status.analysis_allowed and self.binding_verified()),
                now=time.monotonic())
            self.ocr.finish(job, accepted)          # always releases the slot
            if output.duration_ms:
                self.ocr_latency.add(output.duration_ms)
            if not accepted:
                self.ocr_status.set("Wynik OCR odrzucony (okno/klatka zmieniły się w trakcie)")
                continue
            if output.error:
                self.ocr_status.set(output.error)
                if job.kind == "auto":
                    self.ocr.auto_disabled_reason = "auto-OCR wyłączony po błędzie: " + output.error[:80]
                continue
            self.ocr_status.set(("Odczyt automatyczny" if job.kind == "auto" else "Odczyt ręczny") +
                                f" ({output.duration_ms:.0f} ms) — niezweryfikowany tekst OCR")
            self.set_ocr_text(output.text or "(Nie rozpoznano tekstu w tym obszarze)")
            ctx = self.ocr_context.pop(job.job_id, None)
            here_now = snap.chat_location.text() if (snap and snap.chat_location) else None
            if ctx is not None and (None if ctx.get("location") == "—" else ctx.get("location")) != here_now:
                # switched tab/conversation while OCR was running: this text
                # belongs to a screen that is gone - never file it anywhere
                self.ocr_status.set("Wynik OCR pominięty: w trakcie odczytu zmieniła się zakładka czatu")
                continue
            channel = channel_for(ctx.get("location"), output.messages) if ctx else None
            msgs = output.messages
            if channel and channel.startswith("Private Chat"):
                # a private conversation has only PEva and one person; centred
                # cards there are overlays (server broadcasts, banners), not chat
                msgs = tuple(m for m in msgs if m.side in ("self", "other")
                             and m.body.strip().lower() != "tap to enter text")   # the text box, not a message
            if ctx is not None and msgs and channel:
                new, upd = self.timeline.ingest(channel, msgs, pos=ctx.get("scroll_pos"))
                self.last_reads = (ctx["location"], msgs, time.time())
                self.read_log.append((time.strftime("%H:%M:%S"), channel, ctx.get("scroll_pos"),
                                      msgs, (new, upd)))
                here = len(self.timeline.entries(channel))
                self.timeline_status.set(
                    f"Oś czasu: {channel} — {here} wiad. (+{new} nowych, {upd} już znanych) | "
                    f"razem {self.timeline.total()} w {len(self.timeline.channels)} kanałach | nicków: {len(self.nicks)}")
            if ctx is not None:
                self.last_ocr = {**ctx, "channel": channel, "text": output.text, "lines": output.lines,
                                 "ms": output.duration_ms, "language": output.language,
                                 "at": time.strftime("%Y-%m-%d %H:%M:%S")}

    def set_ocr_text(self, text: str) -> None:
        self.ocr_text.configure(state="normal")
        self.ocr_text.delete("1.0", "end")
        self.ocr_text.insert("1.0", text)
        self.ocr_text.configure(state="disabled")

    # ---------------------------------------------------------- calibration
    def fresh_image(self) -> Image.Image | None:
        snap = self.last_snapshot
        if snap is None or not snap.status.analysis_allowed:
            return None
        crop_ok = self.capture and self.capture.get_statistics().crop_mode in ("client", "client-scaled")
        if not crop_ok:
            return None
        img = self.pipeline.last_image
        t = self.pipeline.last_image_time
        if img is None or t is None or not 0 <= time.monotonic() - t <= self.config.stale_after_ms / 1000.0:
            return None
        return img

    def arm_selection(self) -> None:
        if self.fresh_image() is None:
            self.calibration_status.set("Najpierw zapewnij świeży obraz PEvy (bez minimalizacji, kadr okna zweryfikowany).")
            return
        self.selection_armed = True
        self.drag_start = None
        self.calibration_status.set("Przeciągnij myszą prostokąt na obrazie gry.")

    def on_drag_start(self, event) -> None:
        if not self.selection_armed:
            return
        self.drag_start = (event.x, event.y)
        self.canvas.delete("selection")

    def on_drag(self, event) -> None:
        if not self.drag_start:
            return
        self.canvas.delete("selection")
        x, y = self.drag_start
        self.canvas.create_rectangle(x, y, event.x, event.y, outline="#00c8ff", width=2, tags="selection")

    def on_drag_end(self, event) -> None:
        if not self.selection_armed or not self.drag_start:
            return
        self.selection_armed = False
        x, y = self.drag_start
        self.drag_start = None
        self.canvas.delete("selection")
        image = self.fresh_image()
        if image is None:
            self.calibration_status.set("Odmowa: obraz stał się nieaktualny")
            return
        left, top, width, height = self.display_rect
        x0, x1 = sorted((x, event.x))
        y0, y1 = sorted((y, event.y))
        x0, x1 = max(left, x0), min(left + width, x1)
        y0, y1 = max(top, y0), min(top + height, y1)
        if x1 - x0 < 8 or y1 - y0 < 8:
            self.calibration_status.set("Zaznaczenie za małe lub poza obrazem")
            return
        rect = Rect((x0 - left) / width, (y0 - top) / height, (x1 - x0) / width, (y1 - y0) / height)
        kind = SELECT_OPTIONS[self.select_names.get(self.select_kind.get(), self.select_kind.get())]
        try:
            if kind in ("BAZA", "MAPA", "CZAT"):
                result = self.calibration.set_landmark(kind, rect, image, self.pipeline.last_client_size)
                note = f"dopasowanie {result.score:.2f}, " + ", ".join(
                    f"{k} {v:.2f}" for k, v in result.scores.items() if k != kind)
            elif kind in ("TABS", "SUBTABS"):
                tab = self.calibration.set_tab_bar(kind, rect, image, self.pipeline.last_client_size)
                note = f"teraz aktywna: {tab.label}"
            else:
                snap = self.last_snapshot
                scene = snap.scene.label if (snap and snap.status.ready and snap.scene) else None
                self.calibration.set_region(kind, rect, image.size, scene, self.pipeline.last_client_size)
                note = f"ekran: {scene or 'dowolny rozpoznany'}"
            save_calibration(self.calibration_path, self.calibration)
            self.pipeline.calibration_changed()
            self.ocr.auto_disabled_reason = ""
            self.calibration_status.set(f"Zapisano {kind} ({note}) | " + self.calibration_summary())
        except (ValueError, OSError) as exc:
            self.calibration_status.set(f"Nie zapisano: {exc}")

    def resize_target(self) -> tuple[int, int] | None:
        """Target client size: config width, keeping the calibrated SHAPE."""
        fixed = self.config.fixed_client_size
        cal = self.calibration.content_size
        if fixed and cal:
            return fixed[0], round(fixed[0] * cal[1] / cal[0])
        return fixed or self.calibration.client_size

    def save_ocr_diagnostics(self) -> None:
        """Explicit operator action only: save the LAST OCR read together with
        the frame it came from and an overlay of detected bubbles, into the
        local diagnostics/ folder. Contains chat text: delete after use."""
        data = self.last_ocr
        if not data or data.get("image") is None:
            self.ocr_status.set("Brak odczytu do zapisania — najpierw kliknij „Przeczytaj wskazany obszar TERAZ”.")
            return
        from PIL import ImageDraw
        folder = self.calibration_path.parent / "diagnostics"
        stem = time.strftime("ocr_%Y%m%d_%H%M%S")
        try:
            folder.mkdir(exist_ok=True)
            image = data["image"]
            image.save(folder / f"{stem}.png")
            overlay = image.copy()
            d = ImageDraw.Draw(overlay)
            W, H = overlay.size
            tr = data.get("text_rect")
            if tr is not None:
                d.rectangle([tr.x * W, tr.y * H, (tr.x + tr.w) * W, (tr.y + tr.h) * H], outline=(0, 160, 255), width=2)
            lay, area = data.get("layout"), data.get("layout_rect")
            boxes = []
            if lay is not None and area is not None:
                rw, rh = lay.size
                def conv(b):
                    return (area.x * W + b.x / rw * area.w * W, area.y * H + b.y / rh * area.h * H,
                            area.x * W + (b.x + b.w) / rw * area.w * W, area.y * H + (b.y + b.h) / rh * area.h * H)
                for i, b in enumerate(lay.bubbles):
                    col = (150, 150, 150) if b.kind == "system" else (0, 200, 0) if b.side == "self" else (255, 120, 0)
                    box = conv(b.box)
                    d.rectangle(box, outline=col, width=3)
                    d.text((box[0] + 2, box[1] + 1), str(i + 1), fill=(255, 0, 0))
                    if b.name_box is not None:
                        d.rectangle(conv(b.name_box), outline=(0, 0, 255), width=2)
                    boxes.append(f"{i + 1}: strona={b.side} rodzaj={b.kind}{f' ucięty={b.cut}' if b.cut else ''} nick={'tak' if b.name_box else 'nie'} "
                                 f"kolor={b.fill} ramka={tuple(round(v) for v in box)}")
                for t in lay.times:
                    d.rectangle(conv(t), outline=(120, 120, 120))
            overlay.save(folder / f"{stem}_ramki.png")
            report = [
                f"PEva V2 — zapis OCR ({data['at']}), tryb: {data['kind']}",
                f"ekran: {data['scene']} | czat: {data['location']} | dymki: {data['bubbles']} | "
                f"język: {data['language']} | czas OCR: {data['ms']:.0f} ms",
                "", "=== Odczyt OCR (surowy, niezweryfikowany) ===", data["text"] or "(pusto)",
                "", "=== Wykryte dymki ===", *(boxes or ["(brak)"]),
                "", f"=== Oś czasu: {data['location']} (ostatnie 40, bez duplikatów) ===",
                self.timeline.tail_text(data.get("channel") or data["location"], 40) or "(pusta)",
                "", "=== Ostatnie odczyty ekranów (do analizy osi czasu) ===",
                *self._read_log_lines(data.get("channel") or data["location"]),
            ]
            (folder / f"{stem}.txt").write_text("\n".join(report), encoding="utf-8")
            self.ocr_status.set(f"Zapisano diagnostics/{stem}.txt + .png + _ramki.png (zawiera rozmowy — usuń po analizie).")
        except OSError as exc:
            self.ocr_status.set(f"Nie zapisano: {exc}")

    def save_diagnostic_frame(self) -> None:
        """Explicit operator action only: save ONE fresh, verified game frame
        (content area of the PEva window, nothing else) as PNG in the local
        diagnostics/ folder, for calibration/bubble analysis. Never automatic,
        never uploaded. It can contain chat text: delete when done."""
        image = self.fresh_image()
        if image is None:
            self.calibration_status.set("Odmowa: brak świeżej, zweryfikowanej klatki PEvy.")
            return
        folder = self.calibration_path.parent / "diagnostics"
        try:
            folder.mkdir(exist_ok=True)
            name = time.strftime("frame_%Y%m%d_%H%M%S.png")
            image.save(folder / name)
            self.calibration_status.set(f"Zapisano diagnostics/{name} ({image.width}x{image.height}). "
                                        "Plik może zawierać rozmowy — usuń po analizie.")
        except OSError as exc:
            self.calibration_status.set(f"Nie zapisano klatki: {exc}")

    def restore_window_size(self) -> None:
        """Explicit operator action only: resize the verified PEva window's
        client area. No move, no activation, no input to the game."""
        target = self.resize_target()
        if target is None:
            self.calibration_status.set("Brak docelowego rozmiaru — ustaw fixed_client_size w config.json.")
            return
        if not (self.binding and self.reader and self.binding_verified()):
            self.calibration_status.set("Odmowa: brak zweryfikowanego okna PEvy.")
            return
        hwnd = self.binding.hwnd
        before = self.reader.geometry(hwnd)
        ok, why = self.reader.resize_client(hwnd, *target)
        if not ok:
            self.calibration_status.set(f"Nie zmieniono rozmiaru: {why}")
            return
        self.calibration_status.set(f"Wysłano zmianę rozmiaru na {target[0]}x{target[1]}... sprawdzam")
        self.root.after(900, lambda: self._report_resize(hwnd, before, target))

    def _report_resize(self, hwnd: int, before, target: tuple[int, int]) -> None:
        """Tell the operator what REALLY happened (Unity may refuse/undo it)."""
        if self.closed or not self.reader:
            return
        after = self.reader.geometry(hwnd)
        def size(g):
            if g is None:
                return "?"
            l, t, r, b = g.client
            return f"{r - l}x{b - t}"
        if after is not None:
            l, t, r, b = after.client
            if abs((r - l) - target[0]) <= 2 and abs((b - t) - target[1]) <= 2:
                self.calibration_status.set(f"Okno PEvy: {size(before)} → {size(after)}. Gotowe.")
                return
        self.calibration_status.set(
            f"Gra nie przyjęła zmiany: okno nadal {size(after)} (było {size(before)}). "
            "Ustaw tryb okienkowy/rozdzielczość w ustawieniach gry PEvy albo zmień rozmiar, "
            "przeciągając róg okna. Oczy działają przy każdym rozmiarze o tych samych proporcjach.")

    def clear_calibration(self) -> None:
        if not messagebox.askyesno("PEva V2", "Usunąć wszystkie wzorce i stały rozmiar?\n"
                                   "Stary plik zostanie zachowany jako kopia .bak."):
            return
        self._clear_calibration_files()

    def _clear_calibration_files(self) -> None:
        try:
            if self.calibration_path.exists():
                backup = self.calibration_path.with_name(self.calibration_path.stem + ".bak.json")
                backup.write_text(self.calibration_path.read_text(encoding="utf-8"), encoding="utf-8")
            self.calibration.clear()
            save_calibration(self.calibration_path, self.calibration)
            self.pipeline.calibration_changed()
            self.calibration_status.set("Kalibracja wyczyszczona. " + self.calibration_summary())
        except OSError as exc:
            self.calibration_status.set(f"Nie wyczyszczono: {exc}")

    def close(self) -> None:
        self.closed = True
        for after_id in self._after.values():
            try:
                self.root.after_cancel(after_id)
            except tk.TclError:
                pass
        self.forget_capture()
        self.root.destroy()

    def show(self) -> None:
        self.root.deiconify()
        self.root.lift()

    def run(self) -> None:
        self.root.mainloop()
