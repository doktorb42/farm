"""WGC reader logic with synthetic frames (no Windows needed) + health text."""
import unittest

import numpy as np

from peva.windows.capture import CaptureStatistics, WindowCaptureReader, bottom_black_rows, wgc_options
from peva.windows.capture_health import describe_capture
from peva.windows.discovery import WindowActivity
from tests.synthetic import in_window, render


def reader(geometry=None, interval_ms=250):
    return WindowCaptureReader(123, 7, (480, 270), interval_ms,
                               geometry_provider=(lambda _h: geometry) if geometry else None)


class CaptureReaderTests(unittest.TestCase):
    def test_wgc_options_are_win10_safe(self):
        opts = wgc_options(55)
        self.assertIs(opts["cursor_capture"], False)       # cursor hidden (Win10 19041+)
        self.assertIsNone(wgc_options(55, hide_cursor=False)["cursor_capture"])
        self.assertIsNone(opts["draw_border"])
        self.assertIsNone(opts["minimum_update_interval"])
        self.assertIsNone(opts["window_name"])
        self.assertEqual(opts["window_hwnd"], 55)
        with self.assertRaises(ValueError):
            wgc_options(0)

    def test_frame_cropped_to_client_area(self):
        bgra, window, client = in_window(render("BAZA", 960, 540))
        r = reader((window, client))
        self.assertTrue(r.process_frame(bgra, 1.0))
        p = r.get_latest()
        self.assertEqual((p.width, p.height), (960, 540))
        self.assertEqual(p.crop_mode, "client")
        self.assertEqual(p.session, 7)
        self.assertTrue(np.array_equal(np.asarray(p.analysis_image), np.asarray(render("BAZA"))))
        self.assertLessEqual(p.image.width, 480)

    def test_without_geometry_crop_is_unverified(self):
        bgra, _, _ = in_window(render("BAZA"))
        r = reader()
        r.process_frame(bgra, 1.0)
        self.assertEqual(r.get_latest().crop_mode, "full-frame")

    def test_callbacks_counted_but_previews_throttled(self):
        bgra, window, client = in_window(render("BAZA"))
        r = reader((window, client), interval_ms=250)
        accepted = [r.process_frame(bgra, 1.0 + i * 0.05) for i in range(20)]   # 20 Hz for 1 s
        stats = r.get_statistics()
        self.assertEqual(stats.callbacks, 20)
        self.assertEqual(stats.preview_frames, sum(accepted))
        self.assertLessEqual(stats.preview_frames, 5)
        self.assertGreaterEqual(stats.preview_frames, 3)

    def test_tiny_or_empty_frames_dropped(self):
        r = reader()
        self.assertFalse(r.process_frame(None, 1.0))
        self.assertFalse(r.process_frame(np.zeros((20, 20, 4), np.uint8), 2.0))
        self.assertIsNone(r.get_latest())
        self.assertEqual(r.get_statistics().dropped_small, 2)

    def test_stopped_reader_accepts_nothing_and_forgets_frame(self):
        bgra, window, client = in_window(render("BAZA"))
        r = reader((window, client))
        r.process_frame(bgra, 1.0)
        r.stop()
        self.assertIsNone(r.get_latest())
        self.assertFalse(r.process_frame(bgra, 5.0))
        self.assertFalse(r.running)

    def test_identical_content_tracked_for_frozen_warning(self):
        bgra, window, client = in_window(render("CZAT"))
        r = reader((window, client))
        r.process_frame(bgra, 1.0)
        r.process_frame(bgra, 2.0)
        self.assertEqual(r.get_statistics().last_content_change_at, 1.0)
        bgra2, _, _ = in_window(render("CZAT", chat_lines=5))
        r.process_frame(bgra2, 3.0)
        self.assertEqual(r.get_statistics().last_content_change_at, 3.0)

    def test_geometry_provider_failure_is_not_fatal(self):
        def broken(_):
            raise OSError("window gone")
        bgra, _, _ = in_window(render("BAZA"))
        r = WindowCaptureReader(1, 1, (100, 100), 250, geometry_provider=broken)
        self.assertTrue(r.process_frame(bgra, 1.0))
        self.assertEqual(r.get_latest().crop_mode, "full-frame")


class CaptureHealthTests(unittest.TestCase):
    BG = WindowActivity(True, False, False)

    def stats(self, **kw):
        base = dict(callbacks=10, preview_frames=5, started_at=0.0, last_callback_at=9.9,
                    last_preview_at=9.8, last_brightness=80.0, last_content_change_at=9.8,
                    crop_mode="client")
        return CaptureStatistics(**{**base, **kw})

    def test_states(self):
        self.assertEqual(describe_capture(self.stats(), self.BG, 10.0).state, "OBRAZ ODEBRANY")
        self.assertEqual(describe_capture(self.stats(preview_frames=0, last_preview_at=None),
                                          self.BG, 10.0).state, "NIE MA KLATKI")
        stale = describe_capture(self.stats(), self.BG, 20.0)
        self.assertEqual(stale.state, "BRAK NOWYCH KLATEK")
        self.assertFalse(stale.has_recent_preview)
        self.assertEqual(describe_capture(self.stats(last_brightness=2.0), self.BG, 10.0).state,
                         "OBRAZ PRAWIE CZARNY")
        frozen = describe_capture(self.stats(last_content_change_at=-100.0), self.BG, 10.0)
        self.assertEqual(frozen.state, "OBRAZ BEZ ZMIAN")
        self.assertTrue(frozen.has_recent_preview)     # informational, not a failure

    def test_callbacks_without_new_preview_are_not_fresh(self):
        # Many WGC callbacks but last *accepted* image is old -> not fresh.
        h = describe_capture(self.stats(callbacks=600, last_callback_at=19.9, last_preview_at=5.0),
                             self.BG, 20.0)
        self.assertFalse(h.has_recent_preview)

    def test_minimized_text(self):
        h = describe_capture(self.stats(), WindowActivity(True, True, False), 10.0)
        self.assertIn("zminimalizowane", h.details)


if __name__ == "__main__":
    unittest.main()


class SettleAfterChangeTests(unittest.TestCase):
    """User report 16.11: black band at the bottom after minimise/restore.
    Frames right after a restore/resize must not be used for ~1 s."""

    def setUp(self):
        self.bgra, window, client = in_window(render("BAZA"))
        self.geo = [(window, client)]
        self.r = WindowCaptureReader(1, 1, (480, 270), 0, geometry_provider=lambda _h: self.geo[0],
                                     settle_seconds=1.0, gap_seconds=1.5)

    def test_gap_after_minimise_waits_one_second(self):
        r = self.r
        self.assertTrue(r.process_frame(self.bgra, 1.0))
        self.assertTrue(r.process_frame(self.bgra, 1.05))
        # minimised: no callbacks for 5 s, then restored
        self.assertFalse(r.process_frame(self.bgra, 6.0))
        self.assertIsNone(r.get_latest())                    # old picture forgotten
        self.assertTrue(r.get_statistics().settling)
        self.assertFalse(r.process_frame(self.bgra, 6.5))
        self.assertTrue(r.process_frame(self.bgra, 7.05))    # >= 1 s and >= 2 frames
        self.assertFalse(r.get_statistics().settling)
        self.assertEqual(r.get_statistics().settle_events, 1)

    def test_half_drawn_frame_after_restore_never_published(self):
        r = self.r
        r.process_frame(self.bgra, 1.0)
        half = self.bgra.copy()
        half[-60:, :, :3] = 0                                 # black band at the bottom
        r.process_frame(half, 5.0)                            # first frame after restore
        r.process_frame(half, 5.3)
        self.assertIsNone(r.get_latest())
        r.process_frame(self.bgra, 6.1)                       # Unity finished redrawing
        content = np.asarray(r.get_latest().analysis_image)
        self.assertGreater(content[-30:].mean(), 20)

    def test_resize_triggers_settle(self):
        r = self.r
        r.process_frame(self.bgra, 1.0)
        big, window, client = in_window(render("BAZA", 1280, 720))
        self.geo[0] = (window, client)
        self.assertFalse(r.process_frame(big, 1.1))
        self.assertTrue(r.get_statistics().settling)
        self.assertTrue(r.process_frame(big, 2.2))
        self.assertEqual(r.get_latest().width, 1280)

    def test_settle_can_be_disabled(self):
        r = WindowCaptureReader(1, 1, (480, 270), 0, settle_seconds=0.0)
        r.process_frame(self.bgra, 1.0)
        self.assertTrue(r.process_frame(self.bgra, 9.0))

    def test_health_reports_settling(self):
        r = self.r
        r.process_frame(self.bgra, 1.0)
        r.process_frame(self.bgra, 5.0)
        h = describe_capture(r.get_statistics(), WindowActivity(True, False, False), 5.1)
        self.assertEqual(h.state, "STABILIZACJA OBRAZU")
        self.assertFalse(h.has_recent_preview)


class BlackBandTests(unittest.TestCase):
    def test_band_counted(self):
        img = np.asarray(render("BAZA")).copy()
        self.assertEqual(bottom_black_rows(img), 0)
        img[-40:] = 0
        self.assertEqual(bottom_black_rows(img), 40)

    def test_band_reported_in_stats(self):
        bgra, window, client = in_window(render("BAZA"))
        bgra = bgra.copy()
        bgra[-50:-1, 1:-1, :3] = 0                  # inside the client area, at the bottom
        r = WindowCaptureReader(1, 1, (480, 270), 0, geometry_provider=lambda _h: (window, client))
        r.process_frame(bgra, 1.0)
        self.assertGreaterEqual(r.get_statistics().black_band_rows, 40)


class CursorFallbackTests(unittest.TestCase):
    """Fake windows_capture module: verifies we hide the cursor and fall back
    to the default only when the OS rejects the cursor toggle."""

    def run_start(self, reject_cursor):
        import sys
        from unittest import mock
        created = []

        class FakeWC:
            def __init__(self, **kw):
                if reject_cursor and kw["cursor_capture"] is False:
                    raise Exception("Toggling cursor capture is not supported by the Graphics Capture API")
                created.append(kw)

            def event(self, fn):
                return fn

            def start_free_threaded(self):
                return mock.Mock()

        mod = mock.Mock(WindowsCapture=FakeWC)
        with mock.patch.dict(sys.modules, {"windows_capture": mod}):
            r = WindowCaptureReader(9, 1, (100, 100))
            r.start()
        return r, created

    def test_cursor_hidden_when_supported(self):
        r, created = self.run_start(reject_cursor=False)
        self.assertIs(created[0]["cursor_capture"], False)
        self.assertTrue(r.get_statistics().cursor_hidden)
        self.assertTrue(r.running)

    def test_fallback_when_os_refuses(self):
        r, created = self.run_start(reject_cursor=True)
        self.assertIsNone(created[-1]["cursor_capture"])
        self.assertFalse(r.get_statistics().cursor_hidden)
        self.assertTrue(r.running)
