import json
import unittest
from pathlib import Path

from farm import hunt
from peva.hands.verify import Word


def words(n):
    d = json.loads((Path(__file__).parent / "data" / "hunt_popup_words.json").read_text())
    return [Word(t, x, y, w, h) for t, x, y, w, h in d[str(n)]]


class PopupTest(unittest.TestCase):
    """Operator recording 17.12 03:41: Snow Leopards Lv.2, 3, 4 (claims 0, 1, 2 of 30)."""

    def test_read(self):
        self.assertEqual(hunt.popup(words(5)).get("level"), 2)
        self.assertEqual((hunt.popup(words(5))["claims"], hunt.popup(words(5))["claims_max"]), (0, 30))
        self.assertEqual(hunt.popup(words(19))["level"], 3)
        self.assertEqual(hunt.popup(words(24))["claims"], 2)
        self.assertEqual(hunt.popup([Word("Monster", 567, 323, 40, 10), Word("30", 728, 328, 14, 10),
                                     Word("My", 567, 355, 14, 10), Word("180", 724, 359, 20, 10)]),
                         {"monster_res": 30, "my_res": 180})


class LevelTest(unittest.TestCase):
    def test_best(self):
        self.assertEqual(hunt.table()[2]["resistance"], 30)       # the popup said 30 for Lv.2
        self.assertEqual(hunt.best_level(180, None), 7)            # Lv.7 needs 160, Lv.8 220
        self.assertEqual(hunt.best_level(180, 4), 4)               # the search bar stops at 4
        self.assertEqual(hunt.best_level(120, None), 5)
        self.assertIsNone(hunt.best_level(5, None))

    def test_squad1(self):
        self.assertTrue(hunt.wants_squad1({"hunt_on": True, "hunt": {"claims": 3}}))
        self.assertFalse(hunt.wants_squad1({"hunt_on": True, "hunt": {"claims": 30}}))
        self.assertFalse(hunt.wants_squad1({"hunt_on": False}))


class SeasonTabTest(unittest.TestCase):
    """17.12 03:54: "①Danger Lurks" (the info icon stuck to the title) was not seen as open."""

    def test_title(self):
        from peva.hands.events import find_word
        w = [Word("①Danger", 520, 30, 60, 14), Word("Lurks", 585, 30, 40, 14)]
        self.assertIsNotNone(find_word(w, "Danger", bottom=72))

    def test_frostbane_levels(self):
        self.assertEqual(hunt.best_level(180, None, "Frostbane"), 7)
        self.assertEqual(hunt.best_level(180, 3, "Frostbane"), 3)


class BuildingDoneTest(unittest.TestCase):
    def test_card_says_done(self):
        from farm import season as S
        st = {"season": {"levels": {"Bio Lab": 3}, "building": {"name": "Bio Lab", "lv": 2, "free_at": 0, "end": 0}}}
        line = S.Season(None, st, upgrades=True).finish()
        self.assertIn("Lv.3", line)
        self.assertNotIn("building", st["season"])


class MarchWindowTest(unittest.TestCase):
    """17.12: 78x "squad 1 not selected" -- the attack window has the rally layout."""

    def test_squad1_framed(self):
        from PIL import Image
        from peva.hands.events import RALLY_SQUAD_OFFSET
        from peva.hands.routines import march_button, selected_squad
        img = Image.open(Path(__file__).parent / "data" / "hunt_march_window.png").convert("RGB")
        self.assertEqual(selected_squad(img, march_button(img), RALLY_SQUAD_OFFSET), 1)

    def test_banner_over_title(self):
        p = hunt.popup(words("banner"))
        self.assertNotIn("level", p)                    # the title is under "Jackpot…"
        self.assertEqual((p["claims"], p["monster_res"], p["my_res"]), (7, 75, 280))


class CreepOnTileTest(unittest.TestCase):
    """17.12 12:30 (every 5 min all day): Frostbane Lv.13 on the found Farmland -- its popup, not the field's."""

    def test_creep_popup(self):
        from peva.hands.routines import creep_popup
        w = [Word("Today'sClaims:7/30", 560, 279, 114, 14), Word("Required", 558, 369, 43, 12),
             Word("Virus", 606, 369, 27, 12), Word("Resistance:280/550", 638, 369, 96, 12)]
        self.assertTrue(creep_popup(w))
        self.assertFalse(creep_popup([Word("Lumberyard", 560, 280, 80, 14), Word("Gatherer:", 560, 330, 60, 12),
                                      Word("N/A", 630, 330, 20, 12), Word("Gather", 640, 520, 40, 12)]))
