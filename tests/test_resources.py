"""farm/resources.py: the top bar, the diary, the reserve, the warehouse table."""
import tempfile
import time
import unittest
from pathlib import Path

from farm import resources as R
from peva.hands.verify import Word


class ResourcesTest(unittest.TestCase):
    def test_bar(self):
        self.assertEqual(R.parse_bar("948.1M 185.3M 204.6M 408.8M"),
                         {"Zent": 948.1e6, "Food": 185.3e6, "Wood": 204.6e6, "Electricity": 408.8e6})
        self.assertEqual(R.parse_bar("948.1M 185.3M"), {})

    def test_diary_and_day_change(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "z.csv"
            now = time.time()
            R.append({"Zent": 100e6, "Food": 50e6, "Wood": 60e6, "Electricity": 70e6}, p, now - 24 * 3600)
            R.append({"Zent": 130e6, "Food": 40e6, "Wood": 90e6, "Electricity": 70e6}, p, now)
            h = R.history(p, now=now)
            self.assertEqual(len(h), 2)
            ch = R.day_change(h)
            self.assertAlmostEqual(ch["Zent"], 30e6)
            self.assertAlmostEqual(ch["Food"], -10e6)
            self.assertIn("jedzenie 40.0M (−10.0M/24 h)", R.summary(h))

    def test_reserve(self):
        st = {"Zent": 948e6, "Food": 85e6, "Wood": 204e6, "Electricity": 408e6}
        self.assertEqual(R.below_reserve(st, 100e6), ["Food"])
        self.assertEqual(R.below_reserve(st, 0), [])
        self.assertEqual(R.below_reserve({}, 100e6), [])        # unread: not blocked
        st = {"Zent": 963e6, "Food": 152e6, "Wood": 152e6, "Electricity": 88e6}   # 15.12 evening
        self.assertEqual(R.below_reserve(st, 100e6), [])
        self.assertEqual(R.below_reserve(dict(st, Electricity=20e6), 100e6), ["Electricity"])

    def test_warehouse_table(self):
        ws = [Word("Wood", 80, 120, 40, 12), Word("1.2G", 180, 120, 30, 12), Word("1.4G", 250, 120, 30, 12),
              Word("Electricity", 80, 160, 60, 12), Word("932.3M", 175, 160, 45, 12), Word("1.3G", 250, 160, 30, 12)]
        t = R.parse_table(ws)
        self.assertEqual(t["Wood"], (1.2e9, 1.4e9))
        self.assertEqual(t["Electricity"], (932.3e6, 1.3e9))
        self.assertIn("prąd: baza 367.7M + skrzynki 932.3M", R.table_summary(t))


if __name__ == "__main__":
    unittest.main()


class FuelTest(unittest.TestCase):
    def test_profile_fuel(self):
        self.assertEqual(R.fuel_in([Word("967", 0, 0, 1, 1), Word("3,673/150", 0, 0, 1, 1)]), 3673)
        self.assertEqual(R.fuel_in([Word("3,673 / 150", 0, 0, 1, 1)]), 3673)
        self.assertIsNone(R.fuel_in([Word("17/38", 0, 0, 1, 1)]))


class SpeedupTest(unittest.TestCase):
    def test_durations(self):
        self.assertAlmostEqual(R.duration_h("2d10h40m"), 58 + 40 / 60)
        self.assertAlmostEqual(R.duration_h("4d9hOm"), 105)
        self.assertIsNone(R.duration_h("Total"))
        ws = [Word("Research", 540, 360, 60, 12), Word("Speedup", 600, 360, 55, 12), Word("4d9h0m", 705, 360, 45, 12)]
        self.assertEqual(R.parse_speedups(ws), {"research": 105.0})


class BarIconsTest(unittest.TestCase):
    """The game shows the four stocks in a changing order (10.12): each by its icon."""
    def frame(self, name):
        from PIL import Image
        img = Image.new("RGB", (1280, 720), (40, 40, 40))
        img.paste(Image.open(Path(__file__).parent / "data" / name), (0, 0))
        return img

    def test_orders(self):
        self.assertEqual([k for k, _ in R.bar_icons(self.frame("bar_order1.png"))],
                         ["Zent", "Food", "Wood", "Electricity"])
        self.assertEqual([k for k, _ in R.bar_icons(self.frame("bar_order2.png"))],
                         ["Electricity", "Zent", "Food", "Wood"])

    def test_no_bar(self):
        from PIL import Image
        self.assertEqual(R.bar_icons(Image.new("RGB", (1280, 720), (90, 90, 90))), [])


def test_parse_table_twice_read_cells():
    """15.12: Windows' and the graphics card's words together -- every cell twice. The
    operator's screen: Wood 1.3G / 1.4G, Food 1.1G / 1.3G, Zent 431.7M / 1.4G."""
    from peva.hands.verify import Word
    from farm.resources import parse_table, table_summary
    words = []
    for name, y, a, b in (("Wood", 278, "1.3G", "1.4G"), ("Food", 321, "1.1G", "1.3G"),
                          ("Zent", 406, "431.7M", "1.4G")):
        words.append(Word(name, 537, y - 7, 40, 14))
        for dx in (0, 2):                                   # two readers, nearly the same place
            words.append(Word(a, 625 + dx, y - 7, 30, 14))
            words.append(Word(b, 720 + dx, y - 7, 28, 14))
    t = parse_table(words)
    assert t["Wood"] == (1.3e9, 1.4e9)
    assert t["Food"] == (1.1e9, 1.3e9)
    assert t["Zent"] == (431.7e6, 1.4e9)
    assert "baza 0K" not in table_summary(t)


def test_table_summary_base_from_bar():
    """The base from the top bar (exact), the boxes from the table (operator 15.12)."""
    from farm.resources import table_summary
    t = {"Wood": (1.3e9, 1.4e9), "Zent": (431.7e6, 1.4e9)}
    s = table_summary(t, {"Wood": 150.4e6, "Zent": 968.6e6, "Food": 149.0e6})
    assert "drewno: baza 150.4M" in s and "Zent: baza 968.6M" in s
    assert "baza 100.0M" in table_summary(t)          # no bar: the rough difference


class FuelSplitTest(unittest.TestCase):
    """17.12: the profile's "4,345/150" was written as 345."""

    def test_split_at_comma(self):
        from farm.resources import fuel_in
        from peva.hands.verify import Word
        words = [Word("4,", 690, 280, 12, 14), Word("345/150", 703, 280, 55, 14)]
        self.assertEqual(fuel_in(words), 4345)

    def test_two_reads_largest(self):
        from farm.resources import fuel_in
        from peva.hands.verify import Word
        self.assertEqual(fuel_in([Word("345/150", 703, 280, 55, 14), Word("4,345/150", 0, 0, 1, 1)]), 4345)
        self.assertEqual(fuel_in([Word("3,673/150", 0, 0, 1, 1)]), 3673)


class JumpConfirmedTest(unittest.TestCase):
    """17.12: electricity 88.8M -> 48.1M (healing) was held back for good; two equal reads go in."""

    def test_second_read_writes(self):
        import tempfile
        import time
        from pathlib import Path
        from farm import resources as R
        R._pending = {}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "z.csv"
            now = time.time()
            R.append({"Zent": 966e6, "Food": 167e6, "Wood": 166e6, "Electricity": 88.8e6}, p, now - 7200)
            new = {"Zent": 955e6, "Food": 168e6, "Wood": 166.6e6, "Electricity": 48.1e6}
            self.assertFalse(R.append(new, p, now - 600))
            self.assertTrue(R.append(dict(new, Electricity=48.0e6), p, now))
            self.assertEqual(R.history(p, now=now)[-1][1]["Electricity"], 48.0e6)
            R.append(dict(new, Food=488e6), p, now)                     # a one-off misread stays out
            self.assertEqual(R.history(p, now=now)[-1][1]["Food"], 168e6)


class BarValueTest(unittest.TestCase):
    """17.12: "48.1M" read as "481M" -- a read without its decimal is not believed alone."""

    def test_values(self):
        from farm.resources import bar_value
        self.assertEqual(bar_value(["48.1M", "48.1M"]), 48.1e6)
        self.assertEqual(bar_value(["481M", "48.1M"]), 48.1e6)
        self.assertIsNone(bar_value(["481M"]))
        self.assertEqual(bar_value(["481M", "481M"]), 481e6)
        self.assertIsNone(bar_value(["48.1M", "88.1M"]))
        self.assertEqual(bar_value(["", "954.9M"]), 954.9e6)
        self.assertEqual(bar_value(["1.1G"]), 1.1e9)


class BarJunkTest(unittest.TestCase):
    """17.12 02:13: the electricity box read "F48.1Mmm3" every time -- no stock was written."""

    def test_junk_around(self):
        from farm.resources import bar_value
        self.assertEqual(bar_value(["F48.1Mmm3", "48.1M"]), 48.1e6)
        self.assertEqual(bar_value(["F48.1Mmm3"]), 48.1e6)
        self.assertIsNone(bar_value(["48.1M 954.9M"]))

    def test_last_box_on_season_map(self):
        from pathlib import Path
        from PIL import Image
        from farm import resources as R
        p = Path(__file__).parent / "data" / "map_season2_bar.png"
        img = Image.open(p).convert("RGB")
        icons = R.bar_icons(img)
        self.assertEqual([k for k, _ in icons], ["Zent", "Food", "Wood", "Electricity"])
        x = icons[-1][1]
        self.assertLess(x + 66, 489)              # the box stops before the snow
