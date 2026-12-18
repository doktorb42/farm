import json
import tempfile
import time
import unittest
from pathlib import Path

from PIL import Image

from peva.hands.verify import Word
from peva.recorder import PressTracker, Recorder, describe, nearby, to_image


class RecorderTest(unittest.TestCase):
    def test_press_and_drag(self):
        tr = PressTracker()
        self.assertIsNone(tr.sample(False, (0, 0), 0))
        self.assertIsNone(tr.sample(True, (100, 100), 1))
        self.assertIsNone(tr.sample(True, (104, 101), 1.05))
        p = tr.sample(False, (104, 101), 1.1)
        self.assertFalse(p.drag)
        tr.sample(True, (100, 100), 2)
        self.assertTrue(tr.sample(False, (300, 100), 2.5).drag)

    def test_to_image(self):
        self.assertEqual(to_image(150, 60, (100, 50, 740, 410), (1280, 720)), (100.0, 20.0))
        self.assertIsNone(to_image(50, 60, (100, 50, 740, 410), (1280, 720)))

    def test_nearby(self):
        ws = [Word("Launch", 100, 100, 50, 20), Word("Far", 900, 600, 30, 20)]
        self.assertEqual([w.text for w in nearby(ws, 120, 140)], ["Launch"])

    def test_records_click_inside_game_only(self):
        img = Image.new("RGB", (1280, 720), (10, 10, 10))
        seq = [(False, (0, 0))] * 3 + [(True, (200, 200))] * 3 + [(False, (200, 200))] * 3 \
            + [(True, (5000, 5000))] * 2 + [(False, (5000, 5000))] * 100
        it = iter(seq)

        def mouse():
            time.sleep(0.02)
            return next(it, (False, (0, 0)))
        with tempfile.TemporaryDirectory() as d:
            rec = Recorder(Path(d) / "r", lambda: (1, (0, 0, 1280, 720)), lambda a, t: img,
                           lambda im: [Word("Rally", 180, 190, 60, 20)], mouse)
            rec.last_frame = img
            rec.begin()
            time.sleep(1.2)
            rec.end()
            for th in rec.threads:
                th.join(3)
            lines = (Path(d) / "r" / "steps.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            step = json.loads(lines[0])
            self.assertEqual(step["near"], ["Rally"])
            self.assertTrue((Path(d) / "r" / "step_001.png").exists())
            self.assertTrue((Path(d) / "r" / "final.png").exists())
            self.assertIn("Rally", describe(step))


if __name__ == "__main__":
    unittest.main()


class WheelTest(unittest.TestCase):
    def test_wheel_burst_is_one_step(self):
        img = Image.new("RGB", (1280, 720))
        with tempfile.TemporaryDirectory() as d:
            cb = {}

            def hook(callback):
                cb["f"] = callback
                return lambda: None
            rec = Recorder(Path(d) / "r", lambda: (1, (0, 0, 1280, 720)), lambda a, t: img, lambda im: [],
                           lambda: (time.sleep(0.02), (False, (0, 0)))[1], wheel=hook)
            rec.last_frame = img
            rec.begin()
            for _ in range(3):
                cb["f"](640, 360, -1)
            time.sleep(1.0)
            rec.end()
            for th in rec.threads:
                th.join(3)
            step = json.loads((Path(d) / "r" / "steps.jsonl").read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(step["wheel"], -3)
            self.assertIn("kółko -3", describe(step))
