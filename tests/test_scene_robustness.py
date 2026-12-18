"""Scene recognition across window sizes/aspects, close patterns and unknowns."""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from peva.eyes.vision import EyeCalibration, Rect, detect_scene, load_calibration, save_calibration
from tests.synthetic import render

# Bottom-right button and chat close button at the 960x540 reference layout.
BUTTON = Rect((960 - 78 - 12) / 960, (540 - 78 - 12) / 540, 78 / 960, 78 / 540)
CLOSE = Rect((960 - 56) / 960, 4 / 540, 52 / 960, 52 / 540)

SIZES = [(960, 540, "height"), (1280, 720, "height"), (1920, 1080, "height"),
         (1600, 700, "height"), (800, 600, "height"), (1024, 768, "height"),
         (1366, 768, "width"), (1100, 540, "width")]


def calibrated() -> EyeCalibration:
    cal = EyeCalibration()
    cal.set_landmark("BAZA", BUTTON, render("BAZA"))
    cal.set_landmark("MAPA", BUTTON, render("MAPA"))
    cal.set_landmark("CZAT", CLOSE, render("CZAT"))
    return cal


class SceneRobustnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cal = calibrated()

    def test_all_scenes_all_sizes(self):
        for scene in ("BAZA", "MAPA", "CZAT"):
            for w, h, match in SIZES:
                with self.subTest(scene=scene, size=(w, h), match=match):
                    res = detect_scene(render(scene, w, h, match=match, timer=37), self.cal)
                    self.assertEqual(res.label, scene, res.scores)

    def test_unknown_screens_are_never_claimed(self):
        for w, h, match in SIZES:
            with self.subTest(size=(w, h)):
                self.assertEqual(detect_scene(render("POPUP", w, h, match=match), self.cal).label,
                                 "NIEZNANY")

    def test_black_and_noise_frames_are_unknown(self):
        from PIL import Image
        black = Image.new("RGB", (960, 540))
        noise = Image.fromarray(np.random.default_rng(5).integers(0, 256, (540, 960, 3), dtype=np.uint8))
        for img in (black, noise):
            self.assertEqual(detect_scene(img, self.cal).label, "NIEZNANY")

    def test_timer_and_badge_do_not_change_scene(self):
        for t in (0, 59, 3599):
            self.assertEqual(detect_scene(render("BAZA", timer=t, badge=True), self.cal).label, "BAZA")

    def test_old_fixed_rect_method_would_fail_on_aspect_change(self):
        """Documents why v2 search is needed: the icon is no longer at the
        normalised calibration rectangle when the aspect ratio changes."""
        wide = render("BAZA", 1600, 700)
        old_box = BUTTON.bounds(*wide.size)
        crop = np.asarray(wide.convert("L"))[old_box[1]:old_box[3], old_box[0]:old_box[2]]
        ref = np.asarray(render("BAZA").convert("L"))
        rb = BUTTON.bounds(960, 540)
        ref_crop = ref[rb[1]:rb[3], rb[0]:rb[2]]
        import cv2
        crop = cv2.resize(crop, ref_crop.shape[::-1])
        corr = np.corrcoef(crop.ravel().astype(float), ref_crop.ravel().astype(float))[0, 1]
        self.assertLess(corr, 0.83)          # old threshold -> NIEZNANY
        self.assertEqual(detect_scene(wide, self.cal).label, "BAZA")


class CalibrationSafetyTests(unittest.TestCase):
    def test_indistinguishable_landmark_is_refused(self):
        cal = EyeCalibration()
        cal.set_landmark("BAZA", BUTTON, render("BAZA"))
        # Same icon learned as MAPA on the BAZA screen -> two identical patterns.
        with self.assertRaises(ValueError):
            cal.set_landmark("MAPA", BUTTON, render("BAZA"))
        self.assertNotIn("MAPA", cal.landmarks)

    def test_button_frame_only_is_refused_as_too_similar(self):
        # A rectangle covering only the shared golden frame corner of the
        # toggle button looks the same on BAZA and MAPA.
        frame_corner = Rect((960 - 78 - 12) / 960, (540 - 78 - 12) / 540, 14 / 960, 78 / 540)
        cal = EyeCalibration()
        cal.set_landmark("BAZA", frame_corner, render("BAZA"))
        with self.assertRaises(ValueError):
            cal.set_landmark("MAPA", frame_corner, render("MAPA"))

    def test_large_or_flat_regions_refused(self):
        cal = EyeCalibration()
        with self.assertRaises(ValueError):
            cal.set_landmark("BAZA", Rect(0.1, 0.1, 0.6, 0.6), render("BAZA"))
        from PIL import Image
        with self.assertRaises(ValueError):
            cal.set_landmark("BAZA", Rect(0.1, 0.1, 0.1, 0.1), Image.new("RGB", (960, 540), (90, 90, 90)))

    def test_v1_calibration_requires_recalibration(self):
        cal = EyeCalibration.from_json({"version": 1, "landmarks": {"BAZA": {"rect": [0.9, 0.9, 0.05, 0.07],
                                                                           "fingerprint": "AAAA"}},
                                        "badge": None, "chat_text": None})
        self.assertFalse(cal.ready)
        self.assertIn("v1", cal.notice)
        self.assertEqual(detect_scene(render("BAZA"), cal).label, "NIESKALIBROWANY")

    def test_v1_file_backed_up_on_first_save(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "eye_calibration.json"
            path.write_text(json.dumps({"version": 1, "landmarks": {}}), encoding="utf-8")
            cal = load_calibration(path)
            cal.set_landmark("BAZA", BUTTON, render("BAZA"))
            save_calibration(path, cal)
            self.assertTrue((Path(d) / "eye_calibration.v1.bak.json").exists())
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["version"], 2)

    def test_persisted_v2_roundtrip_and_no_screenshot(self):
        cal = calibrated()
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "c.json"
            save_calibration(path, cal)
            raw = path.read_bytes()
            self.assertLess(len(raw), 60000)
            for magic in (b"PNG", b"JFIF", b"GIF8", b"BM6"):
                self.assertNotIn(magic, raw)
            loaded = load_calibration(path)
            for scene in ("BAZA", "MAPA", "CZAT"):
                self.assertEqual(detect_scene(render(scene, 1280, 720), loaded).label, scene)

    def test_first_calibration_locks_screen_size(self):
        cal = EyeCalibration()
        cal.set_landmark("BAZA", BUTTON, render("BAZA"), client_size=(960, 540))
        self.assertEqual(cal.content_size, (960, 540))
        self.assertEqual(cal.client_size, (960, 540))
        with self.assertRaises(ValueError):
            cal.set_landmark("MAPA", BUTTON, render("MAPA", 1600, 700))     # other shape
        with self.assertRaises(ValueError):
            cal.set_region("TEXT", Rect(0.1, 0.1, 0.3, 0.3), (1600, 700), None)
        cal.set_landmark("MAPA", BUTTON, render("MAPA", 1280, 720))     # same shape: fine
        self.assertEqual(cal.size_matches((1922, 1080)), (True, ""))
        self.assertFalse(cal.size_matches((1600, 700))[0])
        self.assertFalse(cal.size_matches((320, 180))[0])              # too small

    def test_size_lock_persisted_and_clear_unlocks(self):
        cal = calibrated()
        data = EyeCalibration.from_json(cal.to_json())
        self.assertEqual(data.content_size, (960, 540))
        bad = cal.to_json()
        bad["content_size"] = [5, 99999]
        with self.assertRaises(ValueError):
            EyeCalibration.from_json(bad)
        cal.clear()
        self.assertFalse(cal.ready)
        self.assertIsNone(cal.content_size)
        cal.set_landmark("BAZA", BUTTON, render("BAZA", 1280, 720))
        self.assertEqual(cal.content_size, (1280, 720))

    def test_tampered_template_rejected(self):
        data = calibrated().to_json()
        data["landmarks"]["BAZA"]["template"]["w"] = 9999
        with self.assertRaises(ValueError):
            EyeCalibration.from_json(data)
        data = calibrated().to_json()
        data["landmarks"]["BAZA"]["template"]["data"] = "bm90IHpsaWI="
        with self.assertRaises(Exception):
            EyeCalibration.from_json(data)
        data = calibrated().to_json()
        data["landmarks"]["XYZ"] = data["landmarks"].pop("BAZA")
        with self.assertRaises(ValueError):
            EyeCalibration.from_json(data)


if __name__ == "__main__":
    unittest.main()
