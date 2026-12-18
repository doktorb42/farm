"""Title bar / border / black bars must never leak into content coordinates."""
import unittest

import numpy as np

from peva.windows.capture import MarginStabilizer, frame_to_content
from peva.windows.geometry import client_crop, trim_black_margins
from tests.synthetic import in_window, render


class ClientCropTests(unittest.TestCase):
    def test_exact_client_crop_removes_title_bar(self):
        crop = client_crop(962, 572, (100, 50, 1062, 622), (101, 81, 1061, 621))
        self.assertEqual(crop.mode, "client")
        self.assertEqual(crop.box, (1, 31, 961, 571))

    def test_uniform_dpi_scale_is_mapped(self):
        # Coordinates virtualised at 100%, frame physical at 150%.
        crop = client_crop(1443, 858, (100, 50, 1062, 622), (101, 81, 1061, 621))
        self.assertEqual(crop.mode, "client-scaled")
        self.assertEqual(crop.box, (2, 46, 1442, 856))

    def test_inconsistent_geometry_falls_back_unverified(self):
        for args in ((962, 572, None, None),
                     (500, 900, (100, 50, 1062, 622), (101, 81, 1061, 621)),   # non-uniform
                     (962, 572, (100, 50, 1062, 622), (50, 81, 1061, 621)),    # client outside
                     (962, 572, (100, 50, 1062, 622), (101, 81, 120, 100))):   # tiny client
            with self.subTest(args=args):
                crop = client_crop(*args)
                self.assertEqual(crop.mode, "full-frame")
                self.assertFalse(crop.verified)


class BlackMarginTests(unittest.TestCase):
    def test_letterbox_and_pillarbox_trimmed(self):
        g = np.zeros((300, 500), np.uint8)
        g[20:280, 40:460] = 120
        self.assertEqual(trim_black_margins(g), (40, 20, 460, 280))

    def test_one_sided_dark_strip_is_content_not_a_bar(self):
        """Regression (user calibration 1922x1033 -> 1922x1017): a dark strip
        only at the bottom was trimmed, so content size depended on the scene."""
        g = np.full((300, 500), 120, np.uint8)
        g[284:, :] = 0
        self.assertEqual(trim_black_margins(g), (0, 0, 500, 300))
        g[:, :6] = 0                                  # left only, no right bar
        self.assertEqual(trim_black_margins(g), (0, 0, 500, 300))

    def test_dark_scene_not_trimmed(self):
        rng = np.random.default_rng(0)
        g = rng.integers(0, 25, (300, 500), dtype=np.uint8)   # dark but textured
        self.assertEqual(trim_black_margins(g), (0, 0, 500, 300))

    def test_full_black_frame_untouched(self):
        self.assertEqual(trim_black_margins(np.zeros((100, 100), np.uint8)), (0, 0, 100, 100))

    def test_trim_capped(self):
        g = np.zeros((300, 500), np.uint8)
        g[:, 480:] = 200        # 96% of width black on the left
        l, t, r, b = trim_black_margins(g)
        self.assertLessEqual(l, int(500 * 0.3))

    def test_stabilizer_requires_repeats(self):
        s = MarginStabilizer(repeats=3)
        a, b = (0, 0, 100, 100), (10, 0, 90, 100)
        self.assertEqual(s.update(a), a)
        self.assertEqual(s.update(b), a)
        self.assertEqual(s.update(b), a)
        self.assertEqual(s.update(b), b)
        self.assertEqual(s.update(a), b)   # single flicker ignored


class FrameToContentTests(unittest.TestCase):
    def test_resize_resets_margin_stabilizer(self):
        """Regression: after a window resize the old trim box was kept for
        3 frames, cropping the new (larger) image to the old size."""
        s = MarginStabilizer()
        small = in_window(render("BAZA", 960, 540))
        big = in_window(render("BAZA", 1280, 720))
        frame_to_content(small[0], small[1:], s)
        content, _ = frame_to_content(big[0], big[1:], s)
        self.assertEqual(content.shape[:2], (720, 1280))

    def test_content_equals_game_pixels_exactly(self):
        game = render("BAZA", 960, 540)
        bgra, window, client = in_window(game)
        content, crop = frame_to_content(bgra, (window, client))
        self.assertEqual(crop.mode, "client")
        self.assertEqual(content.shape[:2], (540, 960))
        self.assertTrue(np.array_equal(content, np.asarray(game)))

    def test_letterboxed_game_is_unwrapped(self):
        game = render("MAPA", 800, 450)
        bgra, window, client = in_window(game, letterbox=(60, 25))
        content, _ = frame_to_content(bgra, (window, client))
        self.assertEqual(content.shape[:2], (450, 800))
        self.assertTrue(np.array_equal(content, np.asarray(game)))


if __name__ == "__main__":
    unittest.main()
