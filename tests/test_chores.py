"""Alliance help button: found by the game's own icon, nothing else."""
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from peva.hands.chores import TEMPLATES, help_button


class HelpButtonTests(unittest.TestCase):
    def test_found_where_it_is(self):
        tpl = Image.open(Path(TEMPLATES) / "alliance_help.png").convert("RGB")
        frame = Image.new("RGB", (1280, 720), (90, 110, 70))
        frame.paste(tpl, (1192, 529))
        x, y = help_button(frame)
        self.assertAlmostEqual(x, 1192 + tpl.width / 2, delta=1)
        self.assertAlmostEqual(y, 529 + tpl.height / 2, delta=1)

    def test_not_on_a_plain_screen_or_an_orange_square(self):
        self.assertIsNone(help_button(Image.new("RGB", (1280, 720), (90, 110, 70))))
        arr = np.full((720, 1280, 3), (90, 110, 70), np.uint8)
        arr[500:532, 600:632] = (230, 160, 40)            # orange square without the handshake
        self.assertIsNone(help_button(Image.fromarray(arr)))


if __name__ == "__main__":
    unittest.main()
