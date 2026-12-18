"""Copy-check of uncertain messages/nicks: what may be clicked, and when not."""
import unittest

import numpy as np
from PIL import Image

from peva.hands.verify import (SENTINEL, Verifier, Word, is_their_profile, message_menu_copy,
                               profile_dots, survivor_copy)


def W(t, x, y, w=40, h=14):
    return Word(t, x, y, w, h)


SHEET = [W("Copy", 100, 440), W("Translate", 210, 440, 70), W("Reply", 100, 488),
         W("Report", 210, 488, 50), W("Mention", 100, 535, 60)]
SURVIVOR = [W("Survivor", 120, 10, 60, 16), W("Profile", 190, 10, 50, 16),
            W("Survivor", 30, 50, 60), W("DOKTORB", 30, 70, 60), W("Copy", 250, 62),
            W("Friends", 30, 110), W("Delete", 230, 118, 40), W("Friend", 272, 118)]


class FindTests(unittest.TestCase):
    def test_sheet_copy_only_with_whole_sheet(self):
        self.assertEqual(message_menu_copy(SHEET), (120, 447))
        self.assertIsNone(message_menu_copy([w for w in SHEET if w.text != "Report"]))
        self.assertIsNone(message_menu_copy([W("Copy", 100, 440)]))           # some other "Copy"

    def test_survivor_copy_in_survivor_row(self):
        self.assertEqual(survivor_copy(SURVIVOR), (270, 69))
        self.assertIsNone(survivor_copy([w for w in SURVIVOR if w.text != "Friends"]))

    def test_lowercase_survivor_further_down_is_ignored(self):
        # "The survivor cannot see my posts" on the same screen (live 23.11)
        more = SURVIVOR + [W("The", 30, 300), W("survivor", 60, 300, 50)]
        self.assertEqual(survivor_copy(more), (270, 69))

    def test_never_next_to_delete(self):
        bad = [w for w in SURVIVOR if w.text != "Delete"] + [W("Delete", 200, 64)]
        self.assertIsNone(survivor_copy(bad))

    def test_profile_dots_blue_square(self):
        arr = np.full((200, 330, 3), 210, np.uint8)
        arr[20:50, 290:320] = (40, 90, 220)                      # blue "..." button
        title = is_their_profile([W("Their", 20, 25, 50, 18), W("Profile", 80, 25, 60, 18)])
        self.assertIsNotNone(title)
        x, y = profile_dots(Image.fromarray(arr), title)
        self.assertAlmostEqual(x, 304.5, delta=2)
        self.assertAlmostEqual(y, 34.5, delta=2)


class CloseButtonTests(unittest.TestCase):
    def test_red_x_above_their_profile_not_like_button(self):
        from peva.hands.verify import red_close
        arr = np.full((690, 335, 3), 200, np.uint8)
        arr[16:42, 280:313] = (210, 40, 40)            # close button
        arr[570:604, 98:132] = (220, 40, 50)           # "Like" heart button far below
        x, y = red_close(Image.fromarray(arr), W("Their", 33, 66, 48, 16))
        self.assertAlmostEqual(x, 296, delta=2)
        self.assertAlmostEqual(y, 28.5, delta=2)

    def test_white_x_right_of_survivor_title(self):
        from peva.hands.verify import white_close
        arr = np.full((300, 335, 3), (90, 60, 40), np.uint8)
        arr[110:128, 280:300] = 245
        x, y = white_close(Image.fromarray(arr), W("Survivor", 110, 112, 54, 14))
        self.assertAlmostEqual(x, 289.5, delta=2)


class InChatTests(unittest.TestCase):
    def test_chat_recognised_by_box_or_tabs(self):
        from peva.hands.verify import in_chat
        self.assertTrue(in_chat([W("Tap", 1, 1), W("to", 1, 1), W("enter", 1, 1), W("text", 1, 1)]))
        self.assertTrue(in_chat([W("Duel", 1, 1), W("World", 1, 1), W("Alliance", 1, 1)]))
        self.assertFalse(in_chat([W("Power", 1, 1), W("Kills", 1, 1)]))      # profile mid-animation


class FakeOS:
    def __init__(self):
        self.fg, self.pos, self.clicks, self.esc = 1, (5, 5), [], 0

    def foreground(self): return self.fg
    def cursor(self): return self.pos
    def activate(self, h): self.fg = h; return True
    def move(self, x, y): self.pos = (x, y)
    def click(self): self.clicks.append(self.pos)
    def escape(self): self.esc += 1


class FakeClip:
    def __init__(self, text): self.text, self.history = text, []
    def get_text(self): return self.text
    def set_text(self, t): self.text = t; self.history.append(t); return True


class VerifierTests(unittest.TestCase):
    def make(self, screens, on_copy="how you doing??"):
        os_, clip = FakeOS(), FakeClip("operator text")
        img = Image.new("RGB", (1280, 720))
        state = {"i": 0}

        def ocr(_img):
            s = screens[min(state["i"], len(screens) - 1)]
            return s

        orig_click = os_.click

        def click():
            orig_click()
            if state["i"] == 1 and on_copy is not None:      # pressing Copy
                clip.text = on_copy
            state["i"] += 1
        os_.click = click
        os_.escape = lambda: state.__setitem__("i", state["i"] + 1)
        v = Verifier(os_, lambda: (7, (0, 0, 1280, 720)), lambda t, to: img, ocr, clip, wait_s=0)
        return v, os_, clip, img

    def test_drag_presses_slides_releases(self):
        v, os_, clip, img = self.make([[]])
        events = []
        os_.press = lambda: events.append(("down", os_.pos))
        os_.release = lambda: events.append(("up", os_.pos))
        self.assertTrue(v.drag(img, (740, 680), (540, 680)))
        self.assertEqual(events, [("down", (740, 680)), ("up", (540, 680))])
        self.assertEqual(os_.pos, (5, 5))                     # cursor put back

    def test_message_copy_and_clipboard_restored(self):
        v, os_, clip, img = self.make([[], SHEET, [], []])
        got = v.copy_message(img, (150, 300))
        self.assertEqual(got, "how you doing??")
        self.assertEqual(os_.clicks[0], (150, 300))
        self.assertEqual(os_.clicks[1], (120, 447))
        self.assertEqual(clip.text, "operator text")
        self.assertIn(SENTINEL, clip.history)
        self.assertEqual(os_.pos, (5, 5))                    # cursor given back
        self.assertEqual(os_.fg, 1)                          # operator's window back

    def test_no_sheet_no_second_click(self):
        v, os_, clip, img = self.make([[], [W("Copy", 100, 440)], [], []])
        self.assertIsNone(v.copy_message(img, (150, 300)))
        self.assertEqual(len(os_.clicks), 1)
        self.assertEqual(clip.text, "operator text")

    def test_user_moves_mouse_stops(self):
        v, os_, clip, img = self.make([[], SHEET])
        os_.move = lambda x, y: setattr(os_, "pos", (x + 3, y))   # someone else moves it
        self.assertIsNone(v.copy_message(img, (150, 300)))
        self.assertEqual(os_.clicks, [])
        self.assertIn("ruszyłeś myszą — przerwane", v.log)

    def test_scroll_down_wheels_and_gives_mouse_back(self):
        v, os_, clip, img = self.make([[]])
        wheels = []
        os_.wheel = lambda n: wheels.append(n)
        self.assertTrue(v.scroll_down(img, (640, 400)))
        self.assertEqual(wheels, [-1] * 10)
        self.assertEqual(os_.clicks, [])
        self.assertEqual((os_.pos, os_.fg), ((5, 5), 1))
        self.assertEqual(clip.text, "operator text")

    def test_unverified_window_does_nothing(self):
        v, os_, clip, img = self.make([SHEET])
        v.bound = lambda: None
        self.assertIsNone(v.copy_message(img, (150, 300)))
        self.assertEqual(os_.clicks, [])


if __name__ == "__main__":
    unittest.main()


class NavigationTests(unittest.TestCase):
    LIST = [W("Private", 520, 128, 50, 14), W("Chat", 575, 128), W("Group", 700, 128, 50, 14), W("Chat", 755, 128),
            W("LV.27", 595, 170), W("DOKTORB", 640, 170, 70, 14), W("hello", 545, 194),
            W("LV.29", 545, 240), W("[UA0]PantzUP", 590, 240, 90, 14)]

    def frame(self, dots=(176,)):
        arr = np.full((720, 1280, 3), 215, np.uint8)
        for y in dots:
            arr[y - 3:y + 3, 787:795] = (230, 30, 30)            # red "new" dot
        return Image.fromarray(arr)

    def test_only_approved_rows_with_a_red_dot(self):
        from peva.hands.verify import unread_rows
        both = lambda n: n in ("DOKTORB", "PantzUP")  # noqa: E731
        self.assertEqual([r[0] for r in unread_rows(self.frame((176, 246)), self.LIST, both, (472, 805))],
                         ["DOKTORB", "PantzUP"])
        self.assertEqual([r[0] for r in unread_rows(self.frame((176, 246)), self.LIST,
                                                    lambda n: n == "DOKTORB", (472, 805))], ["DOKTORB"])
        self.assertEqual(unread_rows(self.frame(()), self.LIST, both, (472, 805)), [])

    def test_screens(self):
        from peva.hands.verify import in_conversation, on_list
        conv = [W("DOKTORB", 610, 95, 70, 14), W("hi", 560, 300), W("Tap", 540, 680), W("to", 570, 680)]
        self.assertTrue(on_list(self.LIST, 720))
        self.assertFalse(in_conversation(self.LIST + [W("Tap", 500, 90)], 720))
        self.assertTrue(in_conversation(conv, 720, "DOKTORB"))
        self.assertFalse(in_conversation(conv, 720, "PantzUP"))

    def test_open_unread_clicks_the_row_and_confirms(self):
        os_, clip = FakeOS(), FakeClip("x")
        conv = [W("DOKTORB", 610, 95, 70, 14), W("Tap", 540, 680)]
        screens = iter([self.LIST, conv, conv])
        v = Verifier(os_, lambda: (7, (0, 0, 1280, 720)), lambda t, to: self.frame(), lambda i: next(screens),
                     clip, wait_s=0, look_s=0)
        v.region = (472 / 1280, 805 / 1280)
        v._read = lambda img: v.ocr_words(img)                 # fake OCR already in frame pixels
        self.assertEqual(v.open_unread(self.frame(), lambda n: n == "DOKTORB"), "DOKTORB")
        self.assertEqual(len(os_.clicks), 1)
        self.assertEqual(clip.text, "x")                       # clipboard untouched

    def test_back_only_from_a_conversation(self):
        os_ = FakeOS()
        v = Verifier(os_, lambda: (7, (0, 0, 1280, 720)), lambda t, to: self.frame(), lambda i: self.LIST,
                     FakeClip(""), wait_s=0, look_s=0)
        v.region = (472 / 1280, 805 / 1280)
        v._read = lambda img: v.ocr_words(img)
        self.assertFalse(v.back_to_list(self.frame()))
        self.assertEqual(os_.clicks, [])


class RowDotTests(unittest.TestCase):
    def test_dot_after_the_preview_counts_avatar_hearts_dont(self):
        from peva.hands.verify import unread_rows
        arr = np.full((720, 1280, 3), 215, np.uint8)
        arr[333:341, 698:709] = (230, 30, 30)          # dot after "Butch and Rover [Ima..."
        arr[300:310, 484:494] = (230, 30, 30)          # red heart on the avatar frame
        arr[455:463, 484:494] = (230, 30, 30)          # avatar heart in another row
        words = [W("[HVAU]Atrapp", 620, 311, 90, 14), W("[ROXY]OG", 605, 455, 60, 14)]
        rows = unread_rows(Image.fromarray(arr), words, lambda n: True, (472, 805))
        self.assertEqual([r[0] for r in rows], ["Atrapp"])


class ListRefreshAndGroupsTests(unittest.TestCase):
    LIST = NavigationTests.LIST

    def make(self, screens, frames):
        os_ = FakeOS()
        sc, fr = iter(screens), iter(frames)
        last = {"f": frames[0]}

        def frame_after(t, to):
            try:
                last["f"] = next(fr)
            except StopIteration:
                pass
            return last["f"]
        v = Verifier(os_, lambda: (7, (0, 0, 1280, 720)), frame_after, lambda i: next(sc), FakeClip(""),
                     wait_s=0, look_s=0)
        v.region = (472 / 1280, 805 / 1280)
        v._read = lambda img: v.ocr_words(img)
        return v, os_

    def test_refresh_goes_to_friend_post_and_back(self):
        blank = Image.new("RGB", (1280, 720), (215, 215, 215))
        friend = [W("Discover", 560, 130, 60, 14)]
        v, os_ = self.make([friend, self.LIST], [blank])
        self.assertTrue(v.refresh_list(blank, (700, 58), (770, 58)))
        self.assertEqual(os_.clicks, [(700, 58), (770, 58)])

    def test_groups_opened_once_and_back_arrow_once(self):
        arr = np.full((720, 1280, 3), 215, np.uint8)
        arr[300:308, 700:710] = (230, 30, 30)                       # group with a dot
        dotted = Image.fromarray(arr)
        arr2 = np.full((720, 1280, 3), 215, np.uint8)
        arr2[676:694, 487:512] = 245                                # white back arrow
        conv_img = Image.fromarray(arr2)
        clean = Image.new("RGB", (1280, 720), (215, 215, 215))
        conv = [W("hello", 560, 300), W("Tap", 540, 680)]
        v, os_ = self.make([self.LIST, conv, conv, self.LIST, self.LIST],
                           [dotted, dotted, conv_img, conv_img, clean, clean, clean])
        n = v.clear_groups(clean, (720, 139), (560, 139), (472, 805))
        self.assertEqual(n, 1)
        back = [c for c in os_.clicks if c[1] > 640]
        self.assertEqual(len(back), 1)                              # the back arrow: exactly once
        self.assertEqual(os_.clicks[-1], (560, 139))                # and back to Private Chat


class MenuAndReplyBarTests(unittest.TestCase):
    def test_translate_and_reply_only_from_a_whole_sheet(self):
        from peva.hands.verify import message_menu_button
        self.assertEqual(message_menu_button(SHEET, "Translate"), (245, 447))
        self.assertEqual(message_menu_button(SHEET, "Reply"), (120, 495))
        self.assertIsNone(message_menu_button(SHEET, "Report"))
        self.assertIsNone(message_menu_button([w for w in SHEET if w.text != "Copy"], "Reply"))

    def test_reply_bar_above_the_box(self):
        from peva.hands.verify import reply_bar
        bar = [W("OG", 490, 640), W("doktorb:", 515, 640), W("where", 580, 640), W("are", 620, 640),
               W("you", 645, 640), W("from?", 670, 640)]
        self.assertTrue(reply_bar(bar, 720, "where are you from?"))
        self.assertFalse(reply_bar([W("where", 580, 300)], 720, "where are you from?"))   # a bubble, not the bar


class OnListTolerantTests(unittest.TestCase):
    def test_merged_words_and_start_button(self):
        from peva.hands.verify import on_list
        self.assertTrue(on_list([W("PrivateChat", 520, 140), W("GroupChat", 700, 140)], 720))
        self.assertTrue(on_list([W("Start", 600, 690), W("Group", 650, 690), W("Chat", 700, 690)], 720))
        self.assertFalse(on_list([W("Tap", 540, 690), W("hello", 560, 300)], 720))


class SpacedNickTests(unittest.TestCase):
    def test_two_word_nick_with_dot(self):
        from peva.hands.verify import unread_rows
        arr = np.full((720, 1280, 3), 215, np.uint8)
        arr[172:180, 788:798] = (230, 30, 30)
        words = [W("LV.28", 560, 168, 40, 14), W("Cute", 606, 168, 36, 14), W("Face", 648, 168, 36, 14),
                 W("LV.27", 560, 243, 40, 14), W("DOKTORB", 606, 243, 70, 14)]
        rows = unread_rows(Image.fromarray(arr), words, lambda n: n in ("Cute Face", "DOKTORB"), (472, 805))
        self.assertEqual([r[0] for r in rows], ["Cute Face"])
