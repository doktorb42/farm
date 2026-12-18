"""farm/walls.py: the walls' durability and the repair question (operator 15.12)."""
import unittest

from farm import walls


class WallsTest(unittest.TestCase):
    def test_durability_highest_read(self):
        self.assertEqual(walls.durability("City Walls damaged. 26,525/50,400"), (26525, 50400))
        # the icon over the first digits (record_20261215_153408): the higher read wins
        self.assertEqual(walls.durability("525/50,400 26,525/50,400"), (26525, 50400))
        self.assertIsNone(walls.durability("Repair"))

    def test_repair_price(self):
        self.assertEqual(walls.repair_price("Spend 50 Diamonds to restore 12,600 City Wall Durability?"), 50)
        self.assertIsNone(walls.repair_price("Spend 500 Diamonds to buy the pack"))
        self.assertIsNone(walls.repair_price("Confirm"))


if __name__ == "__main__":
    unittest.main()


class BarTextTest(unittest.TestCase):
    def test_split_number_joined(self):
        """15.12 16:07: "41,300/50,400" read as "41" "300/50" "400" (a real failure note)."""
        from pathlib import Path
        from peva.hands.verify import Word
        ws = []
        note = Path(__file__).parent / "data" / "routine_20261215_160733.txt"
        for line in note.read_text(encoding="utf-8").splitlines()[2:]:
            if "\t" not in line:
                continue
            t, g = line.split("\t")
            xy, wh = g.split()
            x, y = map(int, xy.split(","))
            w, h = map(int, wh.split("x"))
            ws.append(Word(t, x, y, w, h))
        self.assertEqual(walls.durability(" ".join(walls.bar_texts(ws))), (41300, 50400))
