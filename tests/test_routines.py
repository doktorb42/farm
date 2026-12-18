"""Chore steps: which labels may be pressed."""
import unittest

from peva.hands.routines import claim_all, side_button
from peva.hands.verify import Word


def W(t, x, y, w=40, h=14):
    return Word(t, x, y, w, h)


class RoutineFindTests(unittest.TestCase):
    def test_side_buttons_only_on_the_right_edge(self):
        words = [W("Alliance", 1230, 556, 50, 12), W("Mail", 1240, 602, 30, 12), W("Alliance", 600, 60)]
        x, y = side_button(words, "Alliance", 1280, 720)
        self.assertAlmostEqual(x, 1255)
        self.assertLess(y, 556)
        self.assertIsNotNone(side_button(words, "Mail", 1280, 720))

    def test_claim_all_at_the_bottom_only(self):
        self.assertIsNotNone(claim_all([W("Claim", 600, 660), W("All", 650, 660)], 720))
        self.assertIsNone(claim_all([W("Claim", 750, 200)], 720))                       # a single Claim in a row
        self.assertIsNone(claim_all([W("Claim", 600, 660), W("All", 650, 660), W("Purchase", 640, 680)], 720))


class SelectedSquadTests(unittest.TestCase):
    def test_yellow_brackets_mark_the_selected_squad(self):
        import numpy as np
        from PIL import Image
        from peva.hands.routines import selected_squad
        march = W("March", 590, 522, 40, 14)            # cx 610, cy 529
        arr = np.full((720, 1280, 3), 90, np.uint8)

        def frame(cx, cy):
            for dx in (-24, 24):
                for dy in (-24, 24):
                    arr[cy + dy - 2:cy + dy + 2, cx + dx - 2:cx + dx + 2] = (240, 190, 40)
        frame(774, 374)                                 # squad 1 framed
        self.assertEqual(selected_squad(Image.fromarray(arr), march), 1)
        arr[:] = 90
        frame(774, 414)                                 # squad 2 framed
        self.assertEqual(selected_squad(Image.fromarray(arr), march), 2)


class CarouselTests(unittest.TestCase):
    def test_cut_labels(self):
        from peva.hands.routines import carousel_match
        self.assertTrue(carousel_match("Farml", "Farmland"))
        self.assertTrue(carousel_match("Lumberya", "Lumberyard"))
        self.assertFalse(carousel_match("Lu", "Lumberyard"))
        self.assertFalse(carousel_match("nd", "Farmland"))
        self.assertFalse(carousel_match("Farml", "Lumberyard"))


class SquadTests(unittest.TestCase):
    def test_timer_means_out(self):
        from peva.hands.routines import squad_busy
        self.assertTrue(squad_busy([W("58s", 1240, 420)]))
        self.assertTrue(squad_busy([W("m37", 1240, 420)]))
        self.assertFalse(squad_busy([W("zz", 1260, 400)]))
        self.assertFalse(squad_busy([]))


if __name__ == "__main__":
    unittest.main()


def _note_words(path):
    """Words from a failure note (diagnostics/routine_*.txt): "text\tx,y wxh" lines."""
    from peva.hands.verify import Word
    out = []
    for line in open(path, encoding="utf-8").read().splitlines()[2:]:
        if "\t" not in line:
            continue
        t, geo = line.split("\t")
        xy, wh = geo.split()
        x, y = (int(v) for v in xy.split(","))
        w, h = (int(v) for v in wh.split("x"))
        out.append(Word(t, x, y, w, h))
    return out


def test_mission_panel_open_on_real_note():
    """15.12 03:11: a bounty mission's panel (Quick Deploy / Dispatch, no X) was left on the map."""
    from pathlib import Path
    from PIL import Image
    from peva.hands.routines import mission_panel_open
    img = Image.new("RGB", (1280, 720))
    note = Path(__file__).parent / "data" / "routine_20261215_031130.txt"
    assert mission_panel_open(img, _note_words(note))
    reward = Path(__file__).parent / "data" / "routine_20261215_014330.txt"   # "Congratulations!", not a mission
    assert not mission_panel_open(img, _note_words(reward))
