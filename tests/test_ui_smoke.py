"""GUI smoke test with fake Sandboxie/windows/WGC (no game, no input).

Skipped automatically when Tk or a display is unavailable. Proves the panel
wires the pipeline correctly: READY -> MINIMIZED/STALE overlay -> LOST,
calibration by drag, manual OCR with a fake OCR engine.
"""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

try:
    import tkinter  # noqa: F401
    HAVE_TK = True
except ImportError:
    HAVE_TK = False

from peva.config import Config
from peva.windows.capture import WindowCaptureReader
from peva.windows.discovery import GameWindow, WindowActivity, WindowGeometry
from tests.synthetic import in_window, render


class FakeBridge:
    def __init__(self, *_a, **_k):
        self.boxes = {10: "PEva", 20: "LastZ_Main"}

    def box_for_pid(self, pid):
        return self.boxes.get(pid)


class FakeWindows:
    def __init__(self):
        self.minimized = False
        self.alive = True
        self.windows = [GameWindow(222, 20, "[#] LastZ [#]", r"D:\AppData\Main\Survival.exe"),
                        GameWindow(111, 10, "[#] LastZ [#]", r"D:\AppData\PEva\Game\Survival.exe")]
        _, self.window_box, self.client_box = in_window(render("BAZA"))

    def enumerate_windows(self):
        return list(self.windows)

    def verify_live(self, binding, box, box_for_pid):
        return self.alive and box_for_pid(binding.pid) == box and binding.pid == 10

    def activity_for_hwnd(self, hwnd):
        return WindowActivity(True, self.minimized, False)

    def geometry(self, hwnd):
        return WindowGeometry(self.window_box, self.client_box)

    accept_resize = True

    def resize_client(self, hwnd, w, h):
        self.resized = (hwnd, w, h)
        if self.accept_resize:
            l, t, _, _ = self.client_box
            self.client_box = (l, t, l + w, t + h)
        return True, ""


class FakeCapture(WindowCaptureReader):
    instances = []

    def start(self):
        self._running = True
        self.settle_seconds = 0.0      # settling has its own tests in test_capture
        FakeCapture.instances.append(self)


@unittest.skipUnless(HAVE_TK and (os.name == "nt" or os.environ.get("DISPLAY")), "Tk/display unavailable")
class UiSmokeTests(unittest.TestCase):
    def setUp(self):
        import peva.ui as ui
        self.fake_windows = FakeWindows()
        self.patches = [mock.patch.object(ui, "SandboxieReader", FakeBridge),
                        mock.patch.object(ui, "WindowsWindowReader", lambda: self.fake_windows),
                        mock.patch.object(ui, "WindowCaptureReader", FakeCapture),
                        # a fresh, uncalibrated start (the project folder holds the real calibration)
                        mock.patch.object(ui, "load_calibration", lambda _p: ui.EyeCalibration())]
        for p in self.patches:
            p.start()
        self.tmp = tempfile.TemporaryDirectory()
        cfg = Config(preview_width=480, preview_height=270,
                     fixed_client_size=getattr(self, "FIXED", None))
        self.win = ui.PlayerWindow(cfg, dpi_mode="test")
        self.win.calibration_path = Path(self.tmp.name) / "eye_calibration.json"
        self.win.root.update()

    def tearDown(self):
        try:
            self.win.close()
        except Exception:
            pass
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def feed(self, scene="BAZA", **kw):
        bgra, window, client = in_window(render(scene, **kw))
        self.fake_windows.window_box, self.fake_windows.client_box = window, client
        cap = self.win.capture
        cap._last = 0.0
        cap.process_frame(bgra, time.monotonic())

    def step(self):
        self.win.update_preview()
        self.win.root.update()
        return self.win.last_snapshot

    def test_full_flow(self):
        from peva.eyes.state import EyeState
        w = self.win
        w.discover()
        self.assertIsNotNone(w.binding)
        self.assertEqual(w.binding.pid, 10, "must bind the PEva box, never the main account")
        self.feed("BAZA")
        snap = self.step()
        self.assertIn(snap.status.state, (EyeState.CALIBRATION_REQUIRED,))

        # Calibrate BAZA by dragging over the bottom-right button on the canvas.
        w.select_kind.set("Baza — statyczna ikona")
        w.arm_selection()
        self.assertTrue(w.selection_armed, w.calibration_status.get())
        left, top, width, height = w.display_rect
        fx0, fy0, fx1, fy1 = (960 - 90) / 960, (540 - 90) / 540, (960 - 12) / 960, (540 - 12) / 540
        ev = lambda x, y: mock.Mock(x=int(left + x * width), y=int(top + y * height))
        w.on_drag_start(ev(fx0, fy0))
        w.on_drag(ev(fx1, fy1))
        w.on_drag_end(ev(fx1, fy1))
        self.assertIn("Zapisano BAZA", w.calibration_status.get())
        self.assertTrue(w.calibration_path.exists())

        time.sleep(0.01)
        self.feed("BAZA", timer=5)
        w.pipeline.last_analysis_at = -1e9
        snap = self.step()
        self.assertIs(snap.status.state, EyeState.READY, snap.status)
        self.assertEqual(snap.scene.label, "BAZA")
        self.assertIn("READY", w.state_var.get())

        # Manual OCR without a TEXT region is refused politely.
        w.manual_ocr()
        self.assertIn("TEKSTU", w.ocr_status.get())

        # Minimise -> MINIMIZED and the old image is visibly marked stale.
        self.fake_windows.minimized = True
        snap = self.step()
        self.assertIs(snap.status.state, EyeState.MINIMIZED)
        self.assertTrue(w.canvas.find_withtag("stale"))
        self.fake_windows.minimized = False

        # No new frames for > stale limit -> STALE.
        w.capture._preview = w.capture._preview.__class__(
            **{**w.capture._preview.__dict__, "sampled_at": time.monotonic() - 10})
        snap = self.step()
        self.assertIs(snap.status.state, EyeState.STALE)

        # Fixed SHAPE: another aspect stops analysis (WRONG_SIZE); the same
        # shape at another size (e.g. after minimise/restore) keeps working.
        self.assertEqual(w.calibration.content_size, (960, 540))
        self.feed("BAZA", w=1600, h=700)
        w.pipeline.last_analysis_at = -1e9
        self.assertIs(self.step().status.state, EyeState.WRONG_SIZE)
        self.feed("BAZA", w=1280, h=720)
        w.pipeline.last_analysis_at = -1e9
        self.assertIs(self.step().status.state, EyeState.READY)

        # Window identity lost -> capture dropped, NO_WINDOW.
        self.fake_windows.alive = False
        snap = self.step()
        self.assertIsNone(w.capture)
        self.assertIs(snap.status.state, EyeState.NO_WINDOW)

    def test_restore_after_minimise_restarts_capture(self):
        """User report 16.11: black band after minimise/restore; manual
        'Zatrzymaj' + 'Wznów' fixed it. The panel now restarts WGC itself."""
        w = self.win
        w.discover()
        first = w.capture
        self.feed("BAZA")
        self.step()
        self.fake_windows.minimized = True
        self.step()
        self.fake_windows.minimized = False
        self.step()
        self.assertIsNot(w.capture, first)
        self.assertEqual(w.capture_restarts, 1)
        self.assertIsNotNone(w.binding)
        self.assertEqual(w.binding.pid, 10)

    def test_persistent_black_band_restarts_capture(self):
        import numpy as np
        w = self.win
        w.discover()
        first = w.capture
        bgra, window, client = in_window(render("BAZA"))
        bgra = bgra.copy()
        bgra[-60:-1, 1:-1, :3] = 0
        self.fake_windows.window_box, self.fake_windows.client_box = window, client
        first._last = 0.0
        first.process_frame(bgra, time.monotonic())
        self.step()
        w.black_band_since -= 2.0                    # band visible for > 1.5 s
        self.step()
        self.assertIsNot(w.capture, first)
        self.assertEqual(w.capture_restarts, 1)
        # rate limit: a second restart within 5 s is refused
        w.restart_capture("test")
        self.assertEqual(w.capture_restarts, 1)
        del np

    def test_chat_tab_calibration_and_location_display(self):
        from tests.synthetic import bar_rect
        from tests.test_scene_robustness import CLOSE
        w = self.win
        w.discover()
        self.feed("CZAT", tab="World")
        self.step()
        w.select_kind.set("Czat — pasek zakładek (Duel…Private Chat)")
        w.arm_selection()
        r = bar_rect("tabs")
        left, top, width, height = w.display_rect
        ev = lambda x, y: mock.Mock(x=round(left + x * width), y=round(top + y * height))
        w.on_drag_start(ev(r.x, r.y))
        w.on_drag_end(ev(r.x + r.w, r.y + r.h))
        self.assertIn("teraz aktywna: World", w.calibration_status.get())
        w.calibration.set_landmark("CZAT", CLOSE, render("CZAT", tab="World"))
        time.sleep(0.01)
        self.feed("CZAT", tab="Alliance")
        w.pipeline.last_analysis_at = -1e9
        self.step()
        self.assertIn("Alliance", w.chat_status.get())

    def test_footer_stays_visible_in_a_small_window(self):
        """User report: on a 1920x1040 screen with large scaling the bottom
        metrics line was cut off. Footer is packed first and wraps."""
        w = self.win
        w.root.geometry("820x560")
        w.metrics.set("OBRAZ ODEBRANY | " + "bardzo długi wiersz metryk | " * 12)
        w.metrics2.set("Klatki przyjęte | " * 20)
        for _ in range(3):
            w.root.update()
        bottom = max(lbl.winfo_y() + lbl.winfo_height() for lbl in w.footer_labels)
        self.assertLessEqual(bottom, w.root.winfo_height())
        self.assertGreater(w.footer_labels[1].winfo_height(), 20)     # wrapped, not cut
        self.assertLessEqual(w.root.winfo_width(), w.root.winfo_screenwidth())

    def test_ocr_save_refused_without_read(self):
        self.win.save_ocr_diagnostics()
        self.assertIn("Brak odczytu", self.win.ocr_status.get())
        self.assertFalse((self.win.calibration_path.parent / "diagnostics").exists())

    def test_diagnostic_frame_saved_only_on_request(self):
        w = self.win
        diag = w.calibration_path.parent / "diagnostics"
        w.save_diagnostic_frame()                          # no frame yet -> refused
        self.assertFalse(diag.exists())
        w.discover()
        self.feed("BAZA")
        self.step()
        w.save_diagnostic_frame()
        files = list(diag.glob("frame_*.png"))
        self.assertEqual(len(files), 1)
        from PIL import Image
        self.assertEqual(Image.open(files[0]).size, (960, 540))    # content only, no title bar

    def test_two_peva_windows_is_ambiguous(self):
        from peva.eyes.state import EyeState
        self.fake_windows.windows.append(GameWindow(333, 30, "x", r"D:\AppData\PEva\Game\Survival.exe"))
        self.win.bridge = FakeBridge()
        self.win.reader = self.fake_windows
        self.win.bridge.boxes[30] = "PEva"
        self.win.discover()
        self.assertIsNone(self.win.binding)
        self.assertIs(self.step().status.state, EyeState.AMBIGUOUS)

    def test_manual_ocr_with_fake_engine(self):
        from peva.eyes.vision import Rect
        fake = mock.Mock()
        fake.recognize_pil_sync.return_value = {"text": "player0: hello 0", "lines": [{"text": "player0: hello 0"}]}
        w = self.win
        w.discover()
        self.feed("CZAT")
        self.step()
        w.calibration.set_region("TEXT", Rect(0.0, 0.12, 0.6, 0.85), (960, 540), None)
        with mock.patch.dict(sys.modules, {"winocr": fake}):
            w.manual_ocr()
            for _ in range(50):
                time.sleep(0.02)
                self.feed("CZAT")
                self.step()
                if "player0" in w.ocr_text.get("1.0", "end"):
                    break
        self.assertIn("player0", w.ocr_text.get("1.0", "end"))
        self.assertIsNone(w.ocr.inflight)
        # operator saves this read for diagnosis: txt + frame + overlay
        w.save_ocr_diagnostics()
        diag = w.calibration_path.parent / "diagnostics"
        txt = list(diag.glob("ocr_*.txt"))
        self.assertEqual(len(txt), 1)
        self.assertIn("player0", txt[0].read_text(encoding="utf-8"))
        self.assertEqual(len(list(diag.glob("ocr_*_ramki.png"))), 1)


@unittest.skipUnless(HAVE_TK and (os.name == "nt" or os.environ.get("DISPLAY")), "Tk/display unavailable")
class UiFixedSizeTests(UiSmokeTests):
    FIXED = (1280, 720)

    def test_full_flow(self):          # replaced by the fixed-size flow below
        pass

    def test_manual_ocr_with_fake_engine(self):
        pass

    def test_resize_button_keeps_shape_and_reports_truth(self):
        w = self.win
        w.discover()
        self.feed("BAZA", w=1920, h=1080)
        self.step()
        w.calibration.content_size = (1922, 1017)          # like the user's maximised window
        w.restore_window_size()
        self.assertEqual(self.fake_windows.resized, (111, 1280, 677))   # same shape, ~1280 wide
        w._report_resize(111, None, (1280, 677))
        self.assertIn("Gotowe", w.calibration_status.get())

    def test_resize_refused_by_game_is_reported(self):
        w = self.win
        w.discover()
        self.fake_windows.accept_resize = False
        w.restore_window_size()
        w._report_resize(111, None, (1280, 720))
        self.assertIn("nie przyjęła", w.calibration_status.get())


if __name__ == "__main__":
    unittest.main()
