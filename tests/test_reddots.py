"""farm/reddots.py: a red badge over a labelled side icon -> that icon's task."""
import unittest

from PIL import Image, ImageDraw

from farm import reddots
from peva.hands.verify import Word


class RedDotTest(unittest.TestCase):
    def frame(self):
        img = Image.new("RGB", (1280, 720), (150, 140, 90))
        d = ImageDraw.Draw(img)
        d.ellipse((1260, 522, 1274, 536), fill=(225, 60, 60))      # over "Alliance", a white 6 in it
        d.rectangle((1265, 526, 1268, 532), fill=(240, 240, 240))
        d.ellipse((1264, 569, 1274, 579), fill=(220, 50, 50))      # a plain dot over "Mail"
        d.rectangle((1225, 50, 1280, 60), fill=(220, 50, 50))      # a red band (the calendar): no badge
        return img

    def test_found(self):
        img = self.frame()
        words = [Word("Alliance", 1232, 557, 44, 11), Word("Mail", 1243, 600, 22, 11)]
        got = reddots.found(img, words)
        self.assertIn(("Alliance", ("gifts", "techs")), got)
        self.assertIn(("Mail", ("mail",)), got)
        self.assertEqual(len(got), 2)

    def test_no_label_no_task(self):
        self.assertEqual(reddots.found(self.frame(), []), [])


if __name__ == "__main__":
    unittest.main()
