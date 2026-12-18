import itertools
import tempfile
import unittest
from pathlib import Path

from peva.hands import mapscan as M
from peva.hands.verify import Word


class MapScanTest(unittest.TestCase):
    def test_popup(self):
        ws = [Word("lil", 470, 133, 12, 10), Word("Bane", 484, 133, 30, 10),
              Word("(X:982", 565, 177, 30, 9), Word("Y:350)", 598, 177, 25, 9),
              Word("Power", 456, 199, 30, 9), Word("43,083,733", 560, 199, 55, 9),
              Word("Kills", 456, 217, 20, 9), Word("70,289", 590, 217, 30, 9),
              Word("Alliance", 456, 235, 40, 9), Word("-", 612, 235, 4, 9)]
        rec = M.parse_popup(ws, 545)
        self.assertEqual((rec["nick"], rec["x"], rec["y"], rec["alliance"]), ("lil Bane", 982, 350, ""))
        self.assertIsNone(M.parse_popup([Word("Teleport", 500, 300, 40, 9)], 545))

    def test_nick(self):
        self.assertTrue(M.nick_matches("lil Bane", "lil bane"))
        self.assertTrue(M.nick_matches("[LEAP]Tidão", "tid"))
        self.assertFalse(M.nick_matches("Bane", "lil bane"))
        self.assertFalse(M.nick_matches("anything", ""))

    def test_level(self):
        self.assertEqual(M.parse_level([Word("27", 0, 0, 10, 8)]), 27)
        self.assertEqual(M.parse_level([Word("2O", 0, 0, 10, 8)]), 20)
        self.assertIsNone(M.parse_level([]))

    def test_lookalike(self):
        self.assertTrue(M.maybe_level(21, 27))
        self.assertTrue(M.maybe_level(None, 27))
        self.assertTrue(M.maybe_level(27, 27))
        self.assertFalse(M.maybe_level(13, 27))
        self.assertFalse(M.maybe_level(5, 27))

    def test_spiral(self):
        moves = list(itertools.islice(M.spiral(), 6))
        self.assertEqual([m[:2] for m in moves], [(1, 0), (0, 1), (-1, 0), (-1, 0), (0, -1), (0, -1)])
        self.assertTrue(moves[5][2])

    def test_atlas(self):
        with tempfile.TemporaryDirectory() as d:
            a = M.Atlas(Path(d), "772")
            a.add({"nick": "lil Bane", "x": 982, "y": 350, "level": 27})
            a.add({"nick": "lil Bane", "x": 982, "y": 351, "level": 27})        # the same base again
            b = M.Atlas(Path(d), "772")
            self.assertEqual(len(b.d["players"]), 1)
            self.assertEqual(b.find("lil", 27)[0]["x"], 982)
            self.assertIsNotNone(b.near(983, 351))
            self.assertIsNone(b.near(984, 353))           # a neighbour 2-3 fields away is another base
            self.assertIsNone(b.near(1000, 350))


if __name__ == "__main__":
    unittest.main()
