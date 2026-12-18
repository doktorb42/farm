import unittest

from PIL import Image

from farm.freebies import green, risky
from peva.hands.verify import Word


class FreebiesTest(unittest.TestCase):
    def test_risky_words_block_the_tap(self):
        ws = [Word("Worth", 600, 300, 40, 12), Word("US$", 645, 300, 30, 12), Word("Claim", 600, 600, 40, 12)]
        self.assertEqual(risky(ws, (620, 306), 1280, 720), "Worth")
        self.assertIsNone(risky(ws, (620, 606), 1280, 720))
        self.assertEqual(risky([Word("Use", 600, 300, 30, 12)], (615, 306), 1280, 720), "Use")
        self.assertIsNone(risky([Word("Used", 600, 300, 30, 12)], (615, 306), 1280, 720))

    def test_green_claim_only(self):
        img = Image.new("RGB", (200, 100), (120, 120, 120))
        img.paste((70, 170, 60), (0, 0, 100, 100))
        self.assertTrue(green(img, (50, 50)))
        self.assertFalse(green(img, (150, 50)))


if __name__ == "__main__":
    unittest.main()


class PricesTest(unittest.TestCase):
    def test_gold_only(self):
        from farm.freebies import gold_price
        self.assertEqual(gold_price("80.0K"), 80000)
        self.assertEqual(gold_price("Z24.0K"), 24000)
        self.assertIsNone(gold_price("100"))          # a diamond price
        self.assertIsNone(gold_price("Free"))


class TrainTest(unittest.TestCase):
    def test_counter_and_batch(self):
        from farm.train import batch, counter
        ws = [Word("7958/17580", 500, 402, 66, 14), Word("155", 754, 521, 24, 14)]
        self.assertEqual(counter(ws, 1280, 720), (7958, 17580))
        self.assertEqual(batch(ws, 1280, 720)[0], 155)


class TrainIdleTest(unittest.TestCase):
    def test_idle_pin_found(self):
        from pathlib import Path
        from PIL import Image
        from farm.train import idle_bubbles
        pin = Image.open(Path(__file__).resolve().parents[1] / "peva" / "hands" / "templates" / "train_idle.png")
        img = Image.new("RGB", (1280, 720), (90, 110, 60))
        img.paste(pin, (700, 420))
        img.paste(pin, (800, 480))
        got = idle_bubbles(img)
        self.assertEqual(len(got), 2)
        self.assertEqual(idle_bubbles(Image.new("RGB", (1280, 720), (90, 110, 60))), [])
