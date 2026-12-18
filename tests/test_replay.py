import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw

from farm import plan, replay
from farm.runner import recorded_due
from peva.hands.verify import Word


def screen(button_at=(600, 400), label_color=(40, 120, 220), seed=1):
    """A game-like picture: noisy background + one distinct button."""
    rng = np.random.default_rng(seed)
    a = (rng.integers(60, 90, (720, 1280, 3))).astype("uint8")
    im = Image.fromarray(a)
    d = ImageDraw.Draw(im)
    x, y = button_at
    d.rounded_rectangle((x - 45, y - 18, x + 45, y + 18), 8, fill=label_color)
    d.text((x - 20, y - 6), "Claim", fill=(255, 255, 255))
    d.ellipse((x + 20, y - 30, x + 34, y - 16), fill=(230, 40, 40))
    return im


class PatchTest(unittest.TestCase):
    def test_found_where_it_moved(self):
        rec = screen((600, 400))
        cur = screen((640, 430), seed=2)
        hit = replay.find_patch(rec, cur, 600, 400)
        self.assertIsNotNone(hit)
        x, y, score = hit
        self.assertGreater(score, replay.MATCH_MIN)
        self.assertLess(abs(x - 640), 4)
        self.assertLess(abs(y - 430), 4)

    def test_not_found_when_gone(self):
        rec = screen((600, 400))
        cur = Image.fromarray(np.full((720, 1280, 3), 70, "uint8"))
        hit = replay.find_patch(rec, cur, 600, 400)
        self.assertTrue(hit is None or hit[2] < replay.MATCH_MIN)

    def test_plain_patch_proves_nothing(self):
        plain = Image.fromarray(np.full((720, 1280, 3), 70, "uint8"))
        self.assertIsNone(replay.find_patch(plain, plain, 600, 400))

    def test_other_size_frame(self):
        rec = screen((600, 400))
        cur = screen((600, 400), seed=3).resize((960, 540))
        hit = replay.find_patch(rec, cur, 600, 400)
        self.assertGreater(hit[2], replay.MATCH_MIN)


class ForbiddenTest(unittest.TestCase):
    def test_words(self):
        self.assertEqual(replay.forbidden(["Claim", "Purchase"]), "Purchase")
        self.assertEqual(replay.forbidden(["Use"]), "Use")
        self.assertEqual(replay.forbidden([Word("US$4.99", 0, 0, 5, 5)]), "US$4.99")
        self.assertEqual(replay.forbidden(["Buy"]), "Buy")
        self.assertIsNone(replay.forbidden(["Claim", "Free", "Collect", "Go"]))


def write_recording(folder: Path, steps):
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "steps.jsonl", "w", encoding="utf-8") as f:
        for n, (img, x, y, near) in enumerate(steps, 1):
            img.save(folder / f"step_{n:03d}.png")
            f.write(json.dumps({"n": n, "t": n * 1.0, "x": x, "y": y, "rx": x / 1280, "ry": y / 720,
                                "drag": False, "x1": x, "y1": y, "held_s": 0.1, "size": [1280, 720],
                                "wheel": 0, "near": near, "words": []}) + "\n")


class FakeV:
    def __init__(self):
        self.clicks = []
        self.log = []

    def click_tab(self, img, spot, expect):
        self.clicks.append(spot)
        return True

    def ocr_words(self, img):
        return []


class FakeR:
    def __init__(self, frames):
        self.frames = frames
        self.v = FakeV()
        self.log = []
        self.failure = None

    def frame(self):
        return self.frames[min(len(self.v.clicks), len(self.frames) - 1)]

    def to_base(self):
        return True


class ReplayTest(unittest.TestCase):
    def test_replays_and_follows_moved_buttons(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "record_x"
            write_recording(f, [(screen((600, 400)), 600, 400, ["Claim"]),
                                (screen((300, 200), (200, 160, 40)), 300, 200, ["Free"])])
            live = [screen((620, 410), seed=5), screen((310, 205), (200, 160, 40), seed=6), screen(seed=7)]
            r = FakeR(live)
            with mock.patch.object(replay.time, "sleep", lambda s: None):
                rp = replay.Replayer(r, f, "test")
                self.assertEqual(rp.run(), 2)
            self.assertLess(abs(r.v.clicks[0][0] - 620), 4)
            self.assertLess(abs(r.v.clicks[1][1] - 205), 4)

    def test_stops_when_screen_never_comes(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "record_y"
            write_recording(f, [(screen((600, 400)), 600, 400, [])])
            gone = Image.fromarray(np.full((720, 1280, 3), 70, "uint8"))
            r = FakeR([gone])
            with mock.patch.object(replay, "WAIT_S", 0.05), mock.patch.object(replay.time, "sleep", lambda s: None):
                self.assertEqual(replay.Replayer(r, f, "y").run(), 0)
            self.assertEqual(r.v.clicks, [])
            self.assertIsNotNone(r.failure)

    def test_refuses_forbidden_recording(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "record_z"
            write_recording(f, [(screen(), 600, 400, ["Purchase"])])
            probs = replay.check_recording(replay.load_steps(f))
            self.assertTrue(any("Purchase" in p for p in probs))
            r = FakeR([screen()])
            self.assertEqual(replay.Replayer(r, f, "z").run(), 0)
            self.assertEqual(r.v.clicks, [])

    def test_refuses_forbidden_word_on_screen(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "record_w"
            write_recording(f, [(screen((600, 400)), 600, 400, ["Claim"])])
            r = FakeR([screen((600, 400), seed=9)])
            r.v.ocr_words = lambda img: [Word("Buy", 590, 395, 20, 10)]
            with mock.patch.object(replay.time, "sleep", lambda s: None):
                self.assertEqual(replay.Replayer(r, f, "w").run(), 0)
            self.assertEqual(r.v.clicks, [])


class AnchorTest(unittest.TestCase):
    def test_anchor_is_the_label_not_a_number(self):
        words = [["3/5", 590, 360, 20, 10], ["Claim", 580, 394, 40, 12], ["Reward", 400, 100, 50, 12]]
        a = replay.anchor_of(words, 600, 400)
        self.assertEqual(a[0], "Claim")
        self.assertIsNone(replay.anchor_of([["12:40", 590, 395, 30, 10]], 600, 400))
        self.assertIsNone(replay.anchor_of(words, 100, 600))          # nothing next to the click

    def test_find_anchor_nearest_copy(self):
        ws = [Word("Claim", 100, 100, 40, 12), Word("Claim", 700, 420, 40, 12)]
        spot = replay.find_anchor(ws, ("Claim", 0.0, 0.0), 600, 400)
        self.assertLess(abs(spot[0] - 720), 1)
        self.assertIsNone(replay.find_anchor([Word("Free", 1, 1, 5, 5)], ("Claim", 0, 0), 600, 400))

    def test_replay_by_label_when_the_picture_changed(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "record_a"
            f.mkdir()
            screen((600, 400)).save(f / "step_001.png")
            (f / "steps.jsonl").write_text(json.dumps(
                {"n": 1, "t": 1.0, "x": 600, "y": 400, "drag": False, "x1": 600, "y1": 400, "size": [1280, 720],
                 "wheel": 0, "near": ["Claim"], "words": [["Claim", 580, 394, 40, 12]]}) + "\n", encoding="utf-8")
            # another reward around the button: the picture is not the same any more
            other = Image.fromarray(np.full((720, 1280, 3), 70, "uint8"))
            ImageDraw.Draw(other).rectangle((500, 300, 760, 520), fill=(160, 30, 200))
            r = FakeR([other, other])
            r.v.ocr_words = lambda img: [Word("Claim", 690, 444, 40, 12)]
            with mock.patch.object(replay.time, "sleep", lambda s: None):
                self.assertEqual(replay.Replayer(r, f, "a").run(), 1)
            self.assertLess(abs(r.v.clicks[0][0] - 710), 2)
            self.assertTrue(any("po napisie" in x for x in r.log))


class RecordedPlanTest(unittest.TestCase):
    def test_due_and_rows(self):
        rec = [{"name": "misje", "dir": "x", "every_h": 24, "on": True},
               {"name": "rekrut", "dir": "y", "every_h": 4, "on": True},
               {"name": "stare", "dir": "z", "every_h": 24, "on": False}]
        now = 10_000.0
        self.assertEqual(recorded_due(rec, {}, {}, now), ["rec:misje", "rec:rekrut"])
        checked = {"rec:misje": {"at": now, "line": "nagrane „misje”: kroków 5/5"}}
        last = {"rec:misje": now, "rec:rekrut": now}
        self.assertEqual(recorded_due(rec, checked, last, now + 60), [])
        self.assertEqual(recorded_due(rec, checked, last, now + 4 * 3600), ["rec:rekrut"])
        failed = {"rec:misje": {"at": now, "line": "nagrane „misje”: kroków 2/5"}}
        self.assertEqual(recorded_due(rec, failed, last, now + 60), [])            # not at once
        self.assertEqual(recorded_due(rec, failed, last, now + 31 * 60)[:1], ["rec:misje"])
        rows = {r.label: r for r in plan.rows({"checked": checked}, {}, 0, rec)}
        self.assertEqual(rows["Nagrane: misje"].mark, plan.DONE)
        self.assertEqual(rows["Nagrane: rekrut"].mark, plan.TODO)
        self.assertEqual(rows["Nagrane: stare"].mark, plan.OFF)
        self.assertIn("rec:rekrut", plan.todo_tasks({"checked": checked}, {}, 0, rec))

    def test_recorded_ok(self):
        self.assertTrue(plan.recorded_ok("kroków 7/7"))
        self.assertFalse(plan.recorded_ok("kroków 3/7"))
        self.assertFalse(plan.recorded_ok("kroków 0/0"))


if __name__ == "__main__":
    unittest.main()
