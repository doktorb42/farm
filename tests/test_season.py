import unittest

from farm import season as S
from peva.hands.verify import Word


def W(text, cx, cy, w=40, h=14):
    return Word(text, cx - w / 2, cy - h / 2, w, h)


# the Season Buildings screen of the operator's recording 17.12 00:10 (step_060, 1280x720)
SCREEN = [W("2.1K/15.0M", 1025, 27, 70), W("11.2K/15.0M", 1143, 27, 70), W("3,859/H", 1135, 40, 50),
          W("120", 1248, 33, 24),
          W("Smart", 530, 89), W("Greenhouse", 590, 89), W("4/5", 763, 89),
          W("Lv.2", 533, 155), W("Lv.2", 639, 155), W("Lv.3", 745, 155), W("Lv.3", 533, 329),
          W("Season", 620, 394), W("Weekly", 660, 394),
          W("Bio", 500, 510), W("Lab", 528, 510), W("1/1", 763, 510),
          W("Lv.2", 533, 577),
          W("Collect", 1180, 610, 60), W("Resources", 1240, 610, 70), W("750", 1212, 632, 24)]


class SeasonScreenTest(unittest.TestCase):
    def test_top_bar(self):
        self.assertEqual(S.top_bar(SCREEN, 1280, 720),
                         {"frost_core": 2100, "icebloom": 11200, "icebloom_per_h": 3859, "resistance": 120})

    def test_cards(self):
        self.assertEqual(S.card_levels(SCREEN, 1280, 720),
                         {"Smart Greenhouse Ⅰ": 2, "Smart Greenhouse Ⅱ": 2, "Smart Greenhouse Ⅲ": 3,
                          "Smart Greenhouse Ⅳ": 3, "Bio Lab": 2})

    def test_ocr_reads_l_for_1(self):
        words = [W("Bio", 500, 510), W("Lv.l", 533, 577)]
        self.assertEqual(S.card_levels(words, 1280, 720), {"Bio Lab": 1})

    def test_waiting(self):
        self.assertEqual(S.waiting(SCREEN, 1280, 720), 750)
        self.assertIsNone(S.waiting(SCREEN[:5], 1280, 720))

    def test_numbers(self):
        self.assertEqual(S.number("11.9", "K"), 11900)
        self.assertEqual(S.number("1,640"), 1640)
        self.assertEqual(S.number("15,0", "M"), 15e6)

    def test_model_from_screen(self):
        from farm import season_plan as P
        b = P.Base(levels=S.card_levels(SCREEN, 1280, 720), **{k: v for k, v in S.top_bar(SCREEN, 1280, 720).items()
                                                              if k in ("frost_core", "icebloom")})
        self.assertEqual(b.resistance(P.table()), 120)              # the screen says 120 too


class TwoEnginesTest(unittest.TestCase):
    """17.12 01:28: the same words read twice gave 12,400 for both and a 5th greenhouse."""

    def test_duplicates(self):
        twice = SCREEN + [W("2.1K/15.0M", 1027, 28, 70), W("Lv.3", 534, 330), W("655/H", 1140, 41, 40)]
        self.assertEqual(S.top_bar(twice, 1280, 720)["frost_core"], 2100)
        self.assertEqual(S.top_bar(twice, 1280, 720)["icebloom"], 11200)
        self.assertEqual(S.top_bar(twice, 1280, 720)["icebloom_per_h"], 3859)
        self.assertNotIn("Smart Greenhouse Ⅴ", S.card_levels(twice, 1280, 720))


class CornerIconsTest(unittest.TestCase):
    """17.12: the corner bar read by its icons (operator's screenshot, 5,655/H read as 655)."""

    def test_icons_and_boxes(self):
        from pathlib import Path
        from PIL import Image
        img = Image.open(Path(__file__).parent / "data" / "season_buildings_corner.png").convert("RGB").resize((1280, 720))
        icons = S.find_icons(img)
        self.assertEqual(set(icons), {"frost_core", "icebloom", "resistance"})
        self.assertAlmostEqual(icons["frost_core"][0], 971, delta=4)
        self.assertAlmostEqual(icons["icebloom"][0], 1093, delta=4)
        self.assertAlmostEqual(icons["resistance"][0], 1214, delta=4)
        self.assertEqual(S.find_icons(Image.new("RGB", (1280, 720), (40, 60, 90))), {})

    def test_parse_box(self):
        self.assertEqual(S.parse_box("frost_core", "12.4K/15.0M"), 12400)
        self.assertEqual(S.parse_box("icebloom_per_h", "5,655/H"), 5655)
        self.assertEqual(S.parse_box("icebloom_per_h", "5,655"), 5655)
        self.assertEqual(S.parse_box("resistance", "120"), 120)


class PickTest(unittest.TestCase):
    def test_pick(self):
        self.assertEqual(S.pick([655, 5655]), 5655)
        self.assertEqual(S.pick([12400, 12400, 2400]), 12400)
        self.assertIsNone(S.pick([]))
        self.assertIsNone(S.parse_box("frost_core", "2A/5.0"))


class RecoveryTest(unittest.TestCase):
    """17.12 01:55: left on Season Buildings -- the recovery takes the back arrow."""

    def test_back(self):
        from PIL import Image
        from peva.hands.recover import recovery_step
        from farm.screens import where
        words = [W("Smart", 490, 82), W("Green", 534, 82), W("house", 579, 82), W("Boost", 580, 114),
                 W("IcebloomYield", 618, 114), W("Season", 598, 388), W("Weekly", 643, 388)]
        img = Image.new("RGB", (1280, 720))
        what, (x, y) = recovery_step(img, words, None)
        self.assertIn("Season", what)
        self.assertAlmostEqual(x, 25.6, delta=1)
        self.assertEqual(where(words), "Budynki sezonu")


class UpgradeReadTest(unittest.TestCase):
    """Operator recording 17.12 02:22: Greenhouse I upgraded twice, the third short of Frost Core."""

    def words(self, n):
        import json
        from pathlib import Path
        from peva.hands.verify import Word
        d = json.loads((Path(__file__).parent / "data" / "season_upgrade_words.json").read_text())
        return [Word(t, x, y, w, h) for t, x, y, w, h in d[str(n)]]

    def test_tips(self):
        self.assertEqual(S.tips_target(self.words(3)), ("greenhouse", 2))
        self.assertEqual(S.tips_target(self.words(18)), ("greenhouse", 4))
        self.assertIsNone(S.tips_target(self.words(5)))

    def test_window(self):
        ok = S.upgrade_window(self.words(5))
        self.assertTrue(ok)
        self.assertFalse(ok["short"])
        short = S.upgrade_window(self.words(21))
        self.assertTrue(short["short"])
        self.assertEqual(S.upgrade_window(self.words(3)), {})

    def test_fc_income(self):
        self.assertEqual(S.fc_income([]), 0.0)
        self.assertEqual(S.fc_income([[0, 12400, 1], [3600, 4840, 1]]), 0.0)     # spent, not earned
        self.assertAlmostEqual(S.fc_income([[0, 1000, 1], [7200, 3000, 1]]), 1000.0)

    def test_plan_now_waits(self):
        """After the operator's two upgrades: 4,840 cores. Bio Lab 2->3 costs 1,690 + 33,000: with
        20K Icebloom it waits (no greenhouse is payable), with 46K it goes."""
        st = {"season": {"frost_core": 4840, "icebloom": 20000,
                         "levels": {"Smart Greenhouse Ⅰ": 4, "Smart Greenhouse Ⅱ": 3, "Smart Greenhouse Ⅲ": 4,
                                    "Smart Greenhouse Ⅳ": 4, "Bio Lab": 2}}}
        self.assertIsNone(S.Season(None, st, upgrades=True).plan())
        st["season"]["icebloom"] = 46000
        self.assertEqual(S.Season(None, st, upgrades=True).plan()[0], "Bio Lab")


class UpgradeFlowTest(unittest.TestCase):
    """The whole tap sequence on recorded words, with no game: what is tapped, in order."""

    def run_flow(self, window_step):
        from PIL import Image
        from peva.hands.verify import Word
        rd = UpgradeReadTest()
        img = Image.new("RGB", (1280, 720))
        screens = [rd.words(3 if window_step == 5 else 18), [], rd.words(window_step), [],
                   [Word("Level", 600, 180, 60, 20), Word("Up!", 660, 180, 40, 20), Word("Tap", 605, 620, 30, 12)]]
        taps = []

        class R:
            failure = None

            def frame(self):
                return img

            def _click(self, im, xy, what=""):
                taps.append(what)
                return True

        st = {"season": {"levels": {}}}
        s = S.Season(R(), st, upgrades=True)
        it = iter(screens + [[]] * 5)
        s._look = lambda: (img, next(it))
        from unittest import mock
        with mock.patch.object(S.time, "sleep", lambda *_: None):
            return s.upgrade("Smart Greenhouse Ⅰ", 2 if window_step == 5 else 4), taps, st

    def test_upgraded(self):
        line, taps, st = self.run_flow(5)
        self.assertIn("ulepszone", line)
        self.assertTrue(any("Upgrade (nie Finish Now)" in t for t in taps))
        self.assertFalse(any("Finish" in t and "nie Finish" not in t for t in taps))
        self.assertEqual(st["season"]["levels"]["Smart Greenhouse Ⅰ"], 3)

    def test_short_closes(self):
        line, taps, _ = self.run_flow(21)
        self.assertIn("Gain", line)
        self.assertFalse(any("Upgrade (nie Finish Now)" in t for t in taps))


class TechTimesTest(unittest.TestCase):
    """17.12: build times from the base (game table / Duration) and the speed the game applied."""

    def test_measured(self):
        from tech import calc
        self.assertAlmostEqual(calc.measured_speed(3552, 1074), 230.7, delta=0.2)   # GH I 2->3
        st = {}
        calc.learn(st, "construction", 5115, 1546)                                  # GH I 4->5
        self.assertAlmostEqual(calc.build_time(26104, st) / 60, 131, delta=1)       # Bio Lab 2->3: 2 h 11
        self.assertFalse(calc.free_finish(calc.build_time(26104, st)))
        self.assertTrue(calc.free_finish(calc.build_time(3552, st)))
        self.assertEqual(calc.speed({}, "construction"), 75)                        # tech only (no measure)

    def test_window_times(self):
        from peva.hands.verify import Word
        words = [Word("Requirements", 595, 346, 90, 14), Word("Duration:", 665, 490, 50, 12),
                 Word("00:59:12", 725, 490, 40, 12), Word("Upgrade", 685, 509, 40, 12),
                 Word("00:17:54", 695, 525, 40, 12)]
        w = S.upgrade_window(words, 720)
        self.assertEqual((w["duration_s"], w["time_s"]), (3552, 1074))


class SophiaBubbleTest(unittest.TestCase):
    """Operator screenshots 17.12 02:41: the bubble over Greenhouse II after its Upgrade."""

    def test_bubble(self):
        from pathlib import Path
        from PIL import Image
        d = Path(__file__).parent / "data"
        spot = S.find_sophia(Image.open(d / "season_sophia_bubble.png"))
        self.assertIsNotNone(spot)
        self.assertAlmostEqual(spot[0], 640, delta=6)
        self.assertAlmostEqual(spot[1], 297, delta=6)
        self.assertIsNone(S.find_sophia(Image.open(d / "season_building_menu.png")))


class HelpBubbleTest(unittest.TestCase):
    """Operator screenshot 17.12 02:52: the handshake over a building under upgrade."""

    def test_help(self):
        from pathlib import Path
        from PIL import Image
        d = Path(__file__).parent / "data"
        crop = Image.open(d / "season_help_bubble.png").convert("RGB")
        frame = Image.new("RGB", (1280, 720), (120, 160, 200))
        frame.paste(crop, (600, 250))
        spot = S.find_help(frame)
        self.assertIsNotNone(spot)
        self.assertAlmostEqual(spot[0], 600 + crop.width / 2, delta=8)
        self.assertIsNone(S.find_help(Image.open(d / "season_sophia_bubble.png")))
        self.assertIsNone(S.find_help(Image.open(d / "season_building_menu.png")))


class SpeedupWindowTest(unittest.TestCase):
    """Operator recording 17.12 02:53: Bio Lab 2->3, the Speed Up window: 01:56:50 left, 2/42 helps."""

    def test_read(self):
        import shutil
        import subprocess
        from pathlib import Path
        from PIL import Image
        if not shutil.which("tesseract"):
            self.skipTest("no tesseract here (the bot uses Windows OCR)")

        class Wd:
            def __init__(self, t):
                self.text = t

        class V:
            def ocr_words(self, pic):
                pic.save("/tmp/_sp.png")
                t = subprocess.run(["tesseract", "/tmp/_sp.png", "-", "--psm", "7"], capture_output=True,
                                   text=True).stdout.strip()
                return [Wd(t)]

        class R:
            v = V()

        img = Image.open(Path(__file__).parent / "data" / "season_speedup_window.png").convert("RGB")
        info = S.read_speedup(R(), img)
        self.assertEqual(info.get("left_s"), 1 * 3600 + 56 * 60 + 50)
        self.assertEqual((info.get("helps"), info.get("helps_max")), (2, 42))


class HelpBubbleGameSizeTest(unittest.TestCase):
    """17.12 16:05: the handshake at its real size (~0.7 of the first crop) was not tapped."""

    def test_small(self):
        from pathlib import Path
        from PIL import Image
        crop = Image.open(Path(__file__).parent / "data" / "season_help_bubble_game.png").convert("RGB")
        frame = Image.new("RGB", (1280, 720), (120, 160, 200))
        frame.paste(crop, (610, 240))
        spot = S.find_help(frame)
        self.assertIsNotNone(spot)
        self.assertAlmostEqual(spot[0], 610 + 34, delta=10)
