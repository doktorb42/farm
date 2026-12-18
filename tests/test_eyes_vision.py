"""Offline test of actual image differences, calibration, badge and privacy."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from peva.eyes.vision import (EyeCalibration, Rect, ChangeDetector, detect_scene,
                              region_difference, detect_red_badge, load_calibration,
                              save_calibration)


class EyesTests(unittest.TestCase):
    @staticmethod
    def frame(seed: int, color: tuple[int, int, int] = (80, 90, 100)) -> Image.Image:
        rng = np.random.default_rng(seed)
        arr = np.full((300, 500, 3), color, dtype=np.uint8)
        # Simulate a different, stationary icon on the top left.
        pattern = rng.integers(0, 256, (85, 90, 3), dtype=np.uint8)
        arr[20:105, 20:110] = pattern
        return Image.fromarray(arr)

    def test_landmark_self_match_and_alternate_screen_is_unknown(self):
        base, map_img = self.frame(1), self.frame(2)
        cal = EyeCalibration()
        cal.set_landmark("BAZA", Rect(.04, .06, .18, .3), base)
        self.assertEqual(detect_scene(base, cal).label, "BAZA")
        self.assertEqual(detect_scene(map_img, cal).label, "NIEZNANY")

    def test_two_distinct_templates(self):
        base, map_img = self.frame(41), self.frame(42)
        cal = EyeCalibration()
        rect = Rect(.04, .06, .18, .3)
        cal.set_landmark("BAZA", rect, base)
        cal.set_landmark("MAPA", rect, map_img)
        self.assertEqual(detect_scene(base, cal).label, "BAZA")
        self.assertEqual(detect_scene(map_img, cal).label, "MAPA")

    def test_blank_template_cannot_be_learned(self):
        cal = EyeCalibration()
        with self.assertRaises(ValueError):
            cal.set_landmark("BAZA", Rect(0.5, 0.4, .15, .15), self.frame(1))

    def test_missing_templates_fail_closed(self):
        self.assertEqual(detect_scene(self.frame(1), EyeCalibration()).label, "NIESKALIBROWANY")

    def test_landmark_persistence_without_full_frame(self):
        cal = EyeCalibration()
        cal.set_landmark("BAZA", Rect(.04, .06, .18, .3), self.frame(3))
        cal.set_region("BADGE", Rect(.9, .1, .07, .07), (500, 300), "BAZA")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"cal.json"
            save_calibration(path, cal)
            raw = path.read_bytes()
            self.assertNotIn(b"PNG", raw)
            self.assertNotIn(b"JFIF", raw)
            self.assertLess(len(raw), 40000)
            loaded = load_calibration(path)
            self.assertEqual(detect_scene(self.frame(3), loaded).label, "BAZA")
            self.assertIsNotNone(loaded.badge)
            self.assertEqual(loaded.badge.scene, "BAZA")

    def test_bad_json_rejected(self):
        with self.assertRaises(ValueError):
            EyeCalibration.from_json({"version": 999, "landmarks": {}})

    def test_invalid_region_outside_window(self):
        for rect in (Rect(-.1, 0, .2, .2), Rect(0, 0, 1.2, .2), Rect(0, 0, .001, .2)):
            with self.subTest(rect=rect):
                with self.assertRaises(ValueError):
                    rect.validate()

    def test_change_detector_static_and_changed(self):
        detector = ChangeDetector()
        first = self.frame(1)
        second = self.frame(2)
        self.assertIsNone(detector.measure(first))
        self.assertAlmostEqual(detector.measure(first), 0, places=2)
        self.assertGreater(detector.measure(second), 0.20)
        detector.reset()
        self.assertIsNone(detector.measure(second))

    def test_region_difference_ignores_other_regions(self):
        first = self.frame(1)
        changed = np.array(first)
        changed[200:240, 300:400] = (255, 0, 0)
        second = Image.fromarray(changed)
        self.assertEqual(region_difference(first, second, Rect(.04, .06, .18, .3)), 0.0)
        self.assertGreater(region_difference(first, second, Rect(.6, .65, .3, .2)), 5)

    def test_red_badge_reacts_only_in_selected_region(self):
        arr = np.zeros((100, 100, 3), dtype=np.uint8)
        cv2.circle(arr, (80, 20), 7, (255, 0, 0), -1)
        img = Image.fromarray(arr)
        self.assertTrue(detect_red_badge(img, Rect(.65, .05, .3, .3)).potential_red_signal)
        self.assertFalse(detect_red_badge(img, Rect(.05, .5, .3, .3)).potential_red_signal)

    def test_no_red_for_orange_yellow_or_gray(self):
        for color in ((255, 200, 0), (125, 125, 125)):
            with self.subTest(color=color):
                self.assertFalse(detect_red_badge(Image.new("RGB", (100, 100), color),
                                                  Rect(.1, .1, .4, .4)).potential_red_signal)


if __name__ == '__main__':
    unittest.main()
