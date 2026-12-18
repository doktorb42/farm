import tempfile
import unittest
from pathlib import Path

from peva.hands import trucks as T


class W:
    def __init__(self, text):
        self.text = text


class TruckRulesTest(unittest.TestCase):
    def test_772_never(self):
        self.assertFalse(T.allowed_state(772, None))
        self.assertFalse(T.allowed_state(772, 772))
        self.assertFalse(T.allowed_state(None, None))          # unreadable = no attack
        self.assertTrue(T.allowed_state(775, None))

    def test_svs_only_enemy(self):
        self.assertTrue(T.allowed_state(769, 769))
        self.assertFalse(T.allowed_state(775, 769))

    def test_rules_file_cannot_change_772(self):
        with tempfile.TemporaryDirectory() as d:
            T.save_rules(Path(d), {"never_state": 1, "svs_enemy_state": 769})
            r = T.load_rules(Path(d))
            self.assertEqual(r["never_state"], 772)
            self.assertEqual(r["svs_enemy_state"], 769)

    def test_parsing(self):
        self.assertEqual(T.state_of("#769 Lv.25[KHOX]gnaas"), 769)
        self.assertEqual(T.state_of("Owner #77O [x]"), 770)
        self.assertIsNone(T.state_of("Lv.25[KHOX]gnaas"))
        self.assertEqual(T.power_of("11.38M"), 11.38e6)
        self.assertEqual(T.plunders_today([W("Plunders Today:O/4")]), 0)
        self.assertEqual(T.trade_count([W("Count:1/4")]), 1)


if __name__ == "__main__":
    unittest.main()


class SvsExpiryTest(unittest.TestCase):
    def test_svs_ends_by_itself(self):
        import time
        with tempfile.TemporaryDirectory() as d:
            T.save_rules(Path(d), {"svs_enemy_state": 769, "svs_until": time.time() - 1})
            self.assertIsNone(T.load_rules(Path(d))["svs_enemy_state"])
            T.save_rules(Path(d), {"svs_enemy_state": 769, "svs_until": time.time() + 3600})
            self.assertEqual(T.load_rules(Path(d))["svs_enemy_state"], 769)


def test_trucks_on_road_real_screen():
    """15.12 06:13: My Truck with 3 trucks driving and the 4th lane locked -- not a failure."""
    from pathlib import Path
    from PIL import Image
    from peva.hands.trucks import trucks_on_road
    img = Image.open(Path(__file__).parent / "data" / "my_truck_3_on_road.png")
    assert trucks_on_road(img) == 3
    assert trucks_on_road(Image.new("RGB", (1280, 720), (110, 110, 110))) == 0   # empty grey road


def test_refresh_tips_windows():
    """17.12 01:29: the second "Refresh anyway?" (high quality) was handled as the fragment one."""
    from peva.hands.trucks import tips_kind, tips_checkbox
    frag = [W(t) for t in "Tips Current truck rewards include Universal Orange Hero Fragment. Refresh anyway?".split()]
    qual = [W(t) for t in "Tips The current truck is of high quality. Refresh anyway? Don't remind me today.".split()]
    card = [W(t) for t in "505/1 Today's Trade Count 0/4 Arrival Time: Trade Escorts".split()]
    assert tips_kind(frag) == "fragment"
    assert tips_kind(qual) == "quality"
    assert tips_kind(card) is None
    assert tips_kind([W("100"), W("Diamonds"), W("Confirm")]) == "diamonds"
    from peva.hands.verify import Word
    box = tips_checkbox([Word("Don't", 589, 337, 29, 9)], 1280)
    assert abs(box[0] - 575) < 2 and abs(box[1] - 341.5) < 2
