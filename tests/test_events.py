import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from peva.hands import events as E
from peva.hands.verify import Word


class EventsTest(unittest.TestCase):
    def test_apocalypse_time(self):
        ws = [Word("Apocalypse", 0, 0, 10, 10), Word("Time:", 0, 0, 10, 10), Word("2026-11-24", 0, 0, 10, 10),
              Word("20:16:40", 0, 0, 10, 10)]
        self.assertEqual(E.apocalypse_time(ws), dt.datetime(2026, 11, 24, 20, 16, 40))
        self.assertIsNone(E.apocalypse_time([Word("GO", 0, 0, 1, 1)]))

    def test_state_day_and_pending(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "ev.json"
            s = E.EventState(p)
            with mock.patch.object(E, "game_now", return_value=dt.datetime(2026, 11, 24, 23, 0)):
                self.assertEqual(s.rallies_left(), 5)
                for _ in range(5):
                    s.add("rallies")
                self.assertEqual(s.rallies_left(), 0)
                self.assertTrue(s.auto_due(now=10_000_000))
                s.d["auto_at"] = 10_000_000
                self.assertFalse(s.auto_due(now=10_000_100))
                self.assertFalse(s.fury_now())            # 23:00 -> outside 18-21
            with mock.patch.object(E, "game_now", return_value=dt.datetime(2026, 11, 25, 0, 5)):
                self.assertEqual(s.rallies_left(), 5)      # new game day at 00:00
                self.assertTrue(s.fury_now())
                self.assertTrue(s.pending())
            self.assertEqual(E.EventState(p).d["rallies"], 0)

    def test_visible_tabs(self):
        ws = [Word("Tyrant", 560, 700, 40, 12), Word("Furylord", 640, 700, 50, 12), Word("Danger", 700, 700, 40, 12)]
        self.assertEqual(set(E.visible_tabs(ws)), {"The Tyrant", "Furylord", "Danger Lurks"})

    def test_find_word(self):
        ws = [Word("GO", 600, 600, 30, 20), Word("Gold", 600, 100, 30, 20)]
        self.assertEqual(E.find_word(ws, "GO", top=500).text, "GO")


if __name__ == "__main__":
    unittest.main()


class CollectedTest(unittest.TestCase):
    def test_collected_line(self):
        ws = [Word("An", 530, 478, 18, 12), Word("task", 595, 478, 26, 12), Word("rewards", 625, 478, 40, 12)]
        self.assertTrue(E.rewards_collected(ws))
        self.assertFalse(E.rewards_collected([Word("Complete", 500, 478, 50, 12), Word("task", 595, 478, 26, 12),
                                              Word("rewards", 625, 478, 40, 12)]))


class ActivateTest(unittest.TestCase):
    def test_yellow_right_of_red_off(self):
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (1280, 720), (20, 20, 20))
        d = ImageDraw.Draw(img)
        d.rectangle((505, 553, 635, 593), fill=(200, 85, 80))      # Off
        d.rectangle((645, 553, 775, 593), fill=(242, 166, 50))     # Activate
        off = Word("Off", 560, 567, 19, 13)
        self.assertEqual(E.activate_button(img, [off, Word("Adtiüåte-", 686, 566, 52, 14)]), (712.0, 573.0))
        self.assertIsNone(E.activate_button(img, [Word("Adtiüåte-", 686, 566, 52, 14)]))   # no Off read
        d.rectangle((645, 553, 775, 593), fill=(200, 85, 80))      # both red: nothing
        self.assertIsNone(E.activate_button(img, [off]))


class PixelFindersTest(unittest.TestCase):
    def test_zent_blue_only(self):
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (1280, 720), (230, 225, 215))
        d = ImageDraw.Draw(img)
        d.rectangle((505, 507, 638, 547), fill=(250, 180, 50))     # yellow (diamonds)
        d.rectangle((644, 507, 777, 547), fill=(70, 140, 230))     # blue (Zent)
        x, y = E.zent_donate(img)
        self.assertTrue(700 < x < 720 and 520 < y < 535)
        d.rectangle((644, 507, 777, 547), fill=(150, 150, 150))    # greyed out
        self.assertIsNone(E.zent_donate(img))

    def test_thumb(self):
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (1280, 720), (30, 60, 110))
        d = ImageDraw.Draw(img)
        d.ellipse((597, 416, 622, 440), fill=(190, 63, 8))
        d.rectangle((605, 422, 614, 433), fill=(255, 238, 88))
        x, y = E.thumb_up(img)
        self.assertTrue(abs(x - 609) < 3 and abs(y - 428) < 3)


class ShopPriceTest(unittest.TestCase):
    def test_zent_vs_diamond(self):
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (1280, 720), (196, 153, 80))
        d = ImageDraw.Draw(img)
        d.ellipse((500, 358, 516, 374), fill=(230, 200, 60))          # Zent coin
        d.polygon([(720, 360), (736, 360), (728, 374)], fill=(170, 200, 240))   # diamond
        self.assertTrue(E.zent_price(img, Word("40.0K", 522, 359, 33, 12)))
        self.assertFalse(E.zent_price(img, Word("150", 742, 359, 28, 12)))      # plain number = diamonds
        self.assertFalse(E.zent_price(img, Word("1.5K", 742, 359, 28, 12)))     # gem left of it

    def test_fuel_can(self):
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (1280, 720), (196, 153, 80))
        ImageDraw.Draw(img).rectangle((520, 270, 560, 320), fill=(210, 50, 30))
        self.assertTrue(E.fuel_can(img, Word("Free", 525, 360, 30, 12)))
        self.assertFalse(E.fuel_can(img, Word("Free", 725, 360, 30, 12)))
