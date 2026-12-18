import time
import unittest
from unittest import mock

from PIL import Image

from farm import chopper
from peva.hands.verify import Word


class St:
    def __init__(self):
        self.d = {}

    def save(self):
        pass


class ReadTest(unittest.TestCase):
    def test_link_and_ticker(self):
        ws = [Word("State", 540, 618, 30, 10), Word("772", 575, 618, 20, 10), Word("X:338", 600, 618, 30, 10),
              Word("Y:344", 640, 618, 30, 10), Word("Explore", 540, 565, 50, 12), Word("Treasure", 595, 565, 60, 12)]
        got = chopper.links_in(ws)
        self.assertEqual([(c["state"], c["x"], c["y"]) for c in got], [(772, 338, 344)])
        self.assertTrue(chopper.ticker_says([Word("deadman12261:", 0, 0, 5, 5), Word("Explore", 0, 0, 5, 5),
                                             Word("Treasure", 0, 0, 5, 5)]))
        self.assertFalse(chopper.ticker_says([Word("congrats!", 0, 0, 5, 5)]))
        self.assertEqual(chopper.seconds("Exploring 2 0% 00:29:30"), 1770)

    def test_due_only_near_the_end(self):
        st = St()
        c = chopper.Chopper(None, st)
        now = 10000.0
        st.d["choppers"] = {"772:338:344": dict(state=772, x=338, y=344, end=now + 600)}
        with mock.patch.object(chopper.time, "time", lambda: now):
            self.assertIsNone(c.due(now))
            self.assertIsNotNone(c.due(now + 600 - 30))
            st.d["choppers"]["772:338:344"]["tapped"] = True
            self.assertIsNone(c.due(now + 600 - 30))


class FinishTest(unittest.TestCase):
    def test_taps_from_5_s_before_the_end(self):
        clock = {"t": 0.0}
        taps = []

        class V:
            def drag(self, img, a, b, steps=12, hold=0.15):
                taps.append(clock["t"])
                return True

            def ocr_words(self, img):
                return []

        class R:
            log = []
            failure = None
            v = V()

            def frame(self):
                return Image.new("RGB", (1280, 720))

            def _click(self, img, spot, expect=None, what=""):
                pass

            def _dismiss_rewards(self):
                pass

            def to_base(self):
                return True

        st = St()
        st.d["choppers"] = {"772:1:2": dict(state=772, x=1, y=2, end=20.0)}
        c = chopper.Chopper(R(), st)
        c.goto = lambda rec: True
        c._popup = lambda: (None, [], None)

        def sleep(s):
            clock["t"] += s
        with mock.patch.object(chopper.time, "time", lambda: clock["t"]), \
                mock.patch.object(chopper.time, "sleep", sleep):
            line = c.finish(dict(st.d["choppers"]["772:1:2"], key="772:1:2"))
        self.assertTrue(taps)
        self.assertGreaterEqual(taps[0], 20.0 - chopper.TAP_FROM_S)
        self.assertLessEqual(taps[-1], 20.0 + chopper.TAP_UNTIL_S)
        self.assertGreater(len(taps), 30)                     # fast: ~6 taps a second for ~8 s
        self.assertTrue(st.d["choppers"]["772:1:2"]["tapped"])
        self.assertIn("kliknięć", line)


class ScanTest(unittest.TestCase):
    @mock.patch.object(chopper.time, "sleep", lambda s: None)
    def test_only_new_cards_of_our_state(self):
        st = St()
        c = chopper.Chopper(mock.Mock(), st)
        words = [Word("State", 540, 618, 30, 10), Word("775", 575, 618, 20, 10), Word("X:1", 600, 618, 30, 10),
                 Word("Y:2", 640, 618, 30, 10)]
        c.open_alliance_chat = lambda: (Image.new("RGB", (1280, 720)), words)
        self.assertIn("nic nowego", c.scan())                 # another state: not ours
        words[1] = Word("772", 575, 618, 20, 10)
        def look(k):
            st.d["choppers"][k]["retry_at"] = 10 ** 12        # not joined: again only later
            return "ok"
        c.look_and_join = look
        self.assertIn("#772 X:1 Y:2", c.scan())
        self.assertIn("nic nowego", c.scan())                 # the same card again: known, not due yet
        st.d["choppers"]["772:1:2"]["retry_at"] = 0           # its retry time came: looked at again
        self.assertIn("#772 X:1 Y:2: ok", c.scan())
        self.assertIn("(znowu)", str(c.r._click.call_args_list[-1]))
        st.d["choppers"]["772:1:2"]["joined"] = True          # joined: never again
        self.assertIn("nic nowego", c.scan())

    def test_retry_rules(self):
        self.assertTrue(chopper.retry_due({}, now=100))
        self.assertFalse(chopper.retry_due({"joined": True}, now=100))
        self.assertFalse(chopper.retry_due({"tries": chopper.TRIES}, now=100))
        self.assertFalse(chopper.retry_due({"retry_at": 200}, now=100))
        self.assertFalse(chopper.retry_due({"end": 100 + 60}, now=100))      # nearly over
        self.assertTrue(chopper.retry_due({"end": 100 + 3600}, now=100))
        self.assertTrue(chopper.fresh([Word("Send troops to explore and share the", 0, 0, 1, 1)]))


if __name__ == "__main__":
    unittest.main()


class MergeTest(unittest.TestCase):
    def test_longer_y_wins(self):
        win = [dict(state=772, x=611, y=56, spot=(600, 400))]
        gpu = [dict(state=772, x=611, y=564, spot=(602, 404))]
        self.assertEqual([c["y"] for c in chopper.merge_cards(win, gpu)], [564])
        self.assertEqual([c["y"] for c in chopper.merge_cards(gpu, win)], [564])
        self.assertEqual(len(chopper.merge_cards(win, [dict(state=772, x=1, y=2, spot=(0, 100))])), 2)

    def test_over(self):
        st = St()
        c = chopper.Chopper(mock.Mock(), st)
        st.d["choppers"] = {"772:534:553": {"end": 0}}
        c.mark_over([Word("Dowanfarm3's treasure at [534,553] has been fully explored!", 0, 0, 1, 1)])
        self.assertTrue(st.d["choppers"]["772:534:553"]["over"])
        self.assertFalse(chopper.retry_due(st.d["choppers"]["772:534:553"], now=1))


class UnclaimedChestTest(unittest.TestCase):
    """15.12 12:50: the end was missed (the mouse moved) -- the chest ("6/10") still holds our
    reward: the chopper is looked at again until "Congratulations" or the tries run out."""

    def test_retry_unclaimed(self):
        from farm.chopper import CLAIM_TRIES, retry_due
        now = 1_000_000.0
        rec = {"tapped": True, "end": now - 600, "unclaimed": True, "retry_at": now - 1}
        self.assertTrue(retry_due(rec, now))
        self.assertFalse(retry_due(dict(rec, over=True), now))
        self.assertFalse(retry_due(dict(rec, claim_tries=CLAIM_TRIES), now))
        self.assertFalse(retry_due(dict(rec, retry_at=now + 60), now))
        self.assertFalse(retry_due(dict(rec, unclaimed=False), now))     # claimed: done
