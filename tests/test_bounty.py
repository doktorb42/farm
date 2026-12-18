import unittest

from peva.hands import bounty as B
from peva.hands.verify import Word


class BountyTest(unittest.TestCase):
    def test_counters(self):
        ws = [Word("Queue:", 540, 163, 30, 12), Word("6/6", 580, 163, 15, 12), Word("Ally:O/5", 760, 185, 40, 12)]
        self.assertEqual(B.counter(ws, "Queue", 6), 6)
        self.assertEqual(B.counter(ws, "Ally", 5), 0)

    def test_refresh_cost(self):
        self.assertEqual(B.refresh_cost([Word("7/1", 635, 692, 15, 10)], 720), "ticket")
        self.assertEqual(B.refresh_cost([Word("100", 635, 692, 15, 10)], 720), "diamond")
        self.assertEqual(B.refresh_cost([Word("Refresh", 620, 675, 40, 12)], 720), "?")

    def test_tier_colours(self):
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (1280, 720), (187, 194, 201))
        d = ImageDraw.Draw(img)
        d.rectangle((480, 280, 500, 320), fill=(230, 154, 78))          # S card left top
        d.rectangle((590, 280, 610, 320), fill=(202, 164, 201))         # A card middle top
        self.assertEqual([B.card_tier(img, cx, B.GO_Y[0]) for cx in B.CARD_X], ["S", "A", "B"])


if __name__ == "__main__":
    unittest.main()


class PlunderFindersTest(unittest.TestCase):
    def test_orange_icon_needs_level_label(self):
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (1280, 720), (150, 140, 70))
        d = ImageDraw.Draw(img)
        d.rectangle((570, 287, 587, 298), fill=(245, 120, 30))          # S icon
        d.rectangle((572, 302, 586, 312), fill=(40, 40, 40))            # level label
        d.rectangle((577, 304, 580, 310), fill=(240, 240, 240))         # its digit
        d.rectangle((300, 400, 320, 411), fill=(245, 120, 30))          # orange truck part, shadow only
        d.rectangle((300, 414, 320, 424), fill=(40, 40, 40))
        self.assertEqual([(round(x), round(y)) for x, y in B.orange_icons(img)], [(578, 292)])

    def test_copied_state(self):
        self.assertEqual(B.copied_state("Soldier Training [#773 X:549 Y:436]"), 773)
        self.assertIsNone(B.copied_state(None))


class NotBountyTest(unittest.TestCase):
    def test_city_badge_rejected(self):
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (1280, 720), (150, 140, 70))
        d = ImageDraw.Draw(img)
        d.rectangle((570, 287, 587, 298), fill=(245, 120, 30))          # S icon
        d.rectangle((572, 302, 586, 312), fill=(40, 40, 40))
        d.rectangle((577, 304, 580, 310), fill=(240, 240, 240))
        d.rectangle((300, 287, 317, 300), fill=(245, 120, 30))          # city level badge with a white "6"
        d.rectangle((306, 289, 310, 297), fill=(250, 250, 250))
        d.rectangle((302, 302, 316, 312), fill=(40, 40, 40))
        d.rectangle((306, 304, 309, 310), fill=(240, 240, 240))
        d.rectangle((800, 287, 817, 298), fill=(245, 120, 30))          # badge over a long dark name plate
        d.rectangle((770, 302, 850, 312), fill=(40, 40, 40))
        d.rectangle((806, 304, 809, 310), fill=(240, 240, 240))
        self.assertEqual([(round(x), round(y)) for x, y in B.orange_icons(img)], [(578, 292)])

    def test_city_popup_words(self):
        ws = [Word("Owner", 620, 237, 30, 10), Word("Capture", 533, 317, 40, 10)]
        self.assertTrue(B.not_bounty(ws))
        self.assertFalse(B.not_bounty([Word("Soldier", 600, 160, 40, 10), Word("Training", 650, 160, 40, 10), Word("Share", 700, 160, 30, 10)]))
