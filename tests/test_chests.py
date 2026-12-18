"""farm/chests.py: which chests, how many (operator 15.12, record_20261215_152844)."""
import unittest

from farm import chests


class ChestsTest(unittest.TestCase):
    def test_kind_and_tier(self):
        self.assertEqual(chests.chest_kind("Blue Wood Leveled Chest"), ("Wood", "blue"))
        self.assertEqual(chests.chest_kind("Purple Food Leveled Chest"), ("Food", "purple"))
        self.assertEqual(chests.chest_kind("Orange Food Leveled Chest"), ("Food", "orange"))
        self.assertEqual(chests.chest_kind("Food Leveled Chest"), ("Food", "plain"))
        self.assertEqual(chests.chest_kind("Purple Zent Leveled Chest"), (None, "purple"))
        self.assertEqual(chests.chest_kind("8h Peace Shield"), (None, None))

    def test_per_chest_from_the_popup(self):
        self.assertEqual(chests.per_chest("154.8K Wood can be obtained at the current headquarters level."), 154800)
        self.assertEqual(chests.per_chest("1.2M Food can be obtained"), 1_200_000)
        self.assertIsNone(chests.per_chest("can be obtained"))

    def test_how_many(self):
        stock = {"Food": 149.0e6, "Wood": 150.4e6}
        need = chests.missing(stock, 200e6)
        self.assertAlmostEqual(need["Food"], 51.0e6)
        self.assertEqual(chests.how_many(need["Food"], 154_800), 330)      # 51M / 154.8K, rounded up
        self.assertEqual(chests.how_many(0, 154_800), 0)
        self.assertEqual(chests.how_many(5e9, 154_800), chests.MAX_CHESTS)
        self.assertEqual(chests.missing({"Food": 300e6, "Wood": 250e6}, 200e6), {"Food": 0.0, "Wood": 0.0})


if __name__ == "__main__":
    unittest.main()
