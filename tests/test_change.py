"""ROI change tracking: timers/animations must not look like new messages."""
import unittest

import numpy as np
from PIL import Image

from peva.eyes.change import ChangePhase, RegionChangeTracker
from peva.eyes.vision import ChangeDetector, Rect
from tests.synthetic import render

CHAT_ROI = Rect(0.0, 0.12, 0.6, 0.85)


def phases(frames, rect=None, tracker=None):
    t = tracker or RegionChangeTracker()
    return [t.update(f, rect).phase for f in frames]


class ChangeTrackerTests(unittest.TestCase):
    def test_ticking_timer_never_produces_event(self):
        out = phases([render("BAZA", timer=i) for i in range(60)])
        self.assertNotIn(ChangePhase.SETTLED, out)
        self.assertNotIn(ChangePhase.CHANGING, out)

    def test_old_global_detector_does_react_to_timer(self):
        # Baseline: Stage 2 ChangeDetector reports change for a mere clock tick.
        d = ChangeDetector()
        d.measure(render("BAZA", timer=1))
        self.assertGreater(d.measure(render("BAZA", timer=2)), 0.0)

    def test_new_chat_line_gives_exactly_one_settled_event(self):
        frames = [render("CZAT", timer=i, chat_lines=3 if i < 20 else 4) for i in range(40)]
        out = phases(frames, CHAT_ROI)
        self.assertEqual(out.count(ChangePhase.SETTLED), 1)
        first = out.index(ChangePhase.SETTLED)
        self.assertGreaterEqual(first, 20)
        self.assertLessEqual(first, 24)

    def test_no_event_during_warmup(self):
        frames = [render("CZAT", chat_lines=1 + (i % 2)) for i in range(6)]
        self.assertTrue(all(p is ChangePhase.WARMUP for p in phases(frames, CHAT_ROI)))

    def test_continuous_motion_never_settles(self):
        rng = np.random.default_rng(1)
        frames = [Image.fromarray(rng.integers(0, 256, (540, 960, 3), dtype=np.uint8)) for _ in range(30)]
        out = phases(frames, CHAT_ROI)
        self.assertNotIn(ChangePhase.SETTLED, out)
        # Either masked as dynamic (UNSTABLE) or still CHANGING: never OCR mid-motion.
        self.assertTrue(all(p in (ChangePhase.UNSTABLE, ChangePhase.CHANGING) for p in out[10:]))

    def test_animated_corner_is_masked(self):
        # Blinking sprite in the ROI corner on every frame + a real change later.
        def frame(i, lines):
            arr = np.asarray(render("CZAT", chat_lines=lines)).copy()
            if i % 2:
                arr[80:120, 500:560] = (255, 255, 0)
            return Image.fromarray(arr)
        frames = [frame(i, 2) for i in range(25)] + [frame(i, 3) for i in range(25, 45)]
        out = phases(frames, CHAT_ROI)
        self.assertNotIn(ChangePhase.SETTLED, out[:25])
        self.assertEqual(out[25:].count(ChangePhase.SETTLED), 1)

    def test_slow_brightness_drift_absorbed(self):
        base = np.asarray(render("CZAT")).astype(np.float32)
        frames = [Image.fromarray(np.clip(base * (1 + 0.004 * i), 0, 255).astype(np.uint8)) for i in range(40)]
        self.assertNotIn(ChangePhase.SETTLED, phases(frames, CHAT_ROI))

    def test_reset_restarts_warmup(self):
        t = RegionChangeTracker()
        for i in range(10):
            t.update(render("CZAT"), CHAT_ROI)
        t.reset()
        self.assertIs(t.update(render("CZAT"), CHAT_ROI).phase, ChangePhase.WARMUP)


if __name__ == "__main__":
    unittest.main()
