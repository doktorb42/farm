"""Back to the chat: only Reconnect, the chat strip, or a popup's close X."""
import unittest

import cv2
import numpy as np
from PIL import Image

from peva.hands.recover import popup_close, reconnect_button, recovery_step, x_buttons
from peva.hands.verify import Word


def popup_with_x(x=760, y=262, size=20):
    arr = np.full((720, 1280, 3), (60, 60, 70), np.uint8)
    cv2.rectangle(arr, (500, 250), (780, 460), (230, 225, 215), -1)       # dialog
    cv2.rectangle(arr, (500, 250), (780, 278), (80, 60, 50), -1)          # dark title bar
    h = size // 2
    cv2.line(arr, (x - h, y - h), (x + h, y + h), (250, 250, 250), 4)
    cv2.line(arr, (x - h, y + h), (x + h, y - h), (250, 250, 250), 4)
    return Image.fromarray(arr)


class RecoverTests(unittest.TestCase):
    def test_finds_the_close_x(self):
        xs = x_buttons(popup_with_x())
        self.assertEqual(len(xs), 1)
        x, y = popup_close(popup_with_x())
        self.assertAlmostEqual(x, 760, delta=2)
        self.assertAlmostEqual(y, 262, delta=2)

    def test_plus_and_square_are_not_x(self):
        arr = np.full((720, 1280, 3), 60, np.uint8)
        cv2.line(arr, (300, 200), (320, 200), (250, 250, 250), 4)             # "+"
        cv2.line(arr, (310, 190), (310, 210), (250, 250, 250), 4)
        cv2.rectangle(arr, (400, 190), (420, 210), (250, 250, 250), 3)        # square
        self.assertEqual(x_buttons(Image.fromarray(arr)), [])

    def test_low_x_like_icons_are_ignored(self):
        self.assertIsNone(popup_close(popup_with_x(x=22, y=535)))

    def test_reconnect_before_anything(self):
        words = [Word("Connection", 540, 300, 80, 12), Word("Reconnect", 680, 412, 70, 14)]
        self.assertEqual(recovery_step(popup_with_x(), words, None), ("Reconnect", (715.0, 419.0)))
        self.assertIsNone(reconnect_button([Word("Reconnect", 680, 412, 70, 14)]))   # no error text: no

    def test_base_and_map_open_the_chat_only_with_a_new_message_dot(self):
        self.assertIsNone(recovery_step(popup_with_x(), [], "BAZA"))          # nothing new: stay
        arr = np.asarray(popup_with_x()).copy()
        arr[671:679, 1195:1205] = (230, 30, 30)                               # red dot at the strip's end
        what, (x, y) = recovery_step(Image.fromarray(arr), [], "MAPA")
        self.assertTrue(what.startswith("czat na dole ekranu"))
        self.assertGreater(y, 0.9 * 720)

    def test_nothing_safe_nothing_pressed(self):
        blank = Image.new("RGB", (1280, 720), (60, 60, 70))
        self.assertIsNone(recovery_step(blank, [Word("Buy", 600, 400, 30, 14)], None))


if __name__ == "__main__":
    unittest.main()


class ChatVisibleTest(unittest.TestCase):
    def test_tab_bar_means_chat(self):
        from peva.hands.recover import chat_visible, recovery_step
        from peva.hands.verify import Word
        from PIL import Image
        ws = [Word(t, 500 + 60 * i, 90, 40, 12) for i, t in enumerate(["Duel", "World", "Alliance", "Friend", "Private"])]
        self.assertTrue(chat_visible(ws, 720))
        self.assertFalse(chat_visible(ws[:2], 720))
        self.assertIsNone(recovery_step(Image.new("RGB", (1280, 720)), ws, None))


class EventCenterTest(unittest.TestCase):
    def test_words(self):
        from peva.hands.recover import event_center
        from peva.hands.verify import Word
        self.assertTrue(event_center([Word("Furylord", 0, 0, 1, 1), Word("Apocalypse", 0, 0, 1, 1)]))
        self.assertFalse(event_center([Word("Furylord", 0, 0, 1, 1)]))
