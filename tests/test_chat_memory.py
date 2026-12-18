"""Stage 2B: session memory of displayed chat (nick spellings, timeline)."""
import sys
import unittest
from unittest import mock

from PIL import Image

from peva.eyes.chat_memory import BubbleRead, ChatTimeline, NickMemory, canon, same_message


def R(nick, body, side="other", cut=""):
    return BubbleRead(side, nick, body, cut=cut)


class NickMemoryTests(unittest.TestCase):
    def test_ocr_confusions_share_one_display(self):
        m = NickMemory()
        for _ in range(3):
            m.observe("LV.26 ZAZAKHAN")
        self.assertEqual(m.observe("LV.26 7A7AKHAN"), "LV.26 ZAZAKHAN")
        self.assertEqual(m.observe("LV.28 cute Face"), "LV.28 cute Face")   # first sighting stays
        for _ in range(3):
            m.observe("LV.28 Cute Face")
        self.assertEqual(m.observe("LV.28 cute Face"), "LV.28 Cute Face")

    def test_real_letter_differences_are_never_merged(self):
        self.assertNotEqual(canon("Vic-ua"), canon("Vic-uo"))
        self.assertNotEqual(canon("DOKTORB"), canon("DOKTORA"))
        m = NickMemory()
        m.observe("LV.27 Vic-ua"); m.observe("LV.27 Vic-ua")
        self.assertEqual(m.observe("LV.27 Vic-uo"), "LV.27 Vic-uo")

    def test_language_is_remembered_per_nick(self):
        m = NickMemory()
        self.assertIsNone(m.language_for("LV.26 ZAZAKHAN"))
        m.remember_language("LV.26 ZAZAKHAN", "tr")
        self.assertEqual(m.language_for("LV.26 7A7AKHAN"), "tr")


class SameMessageTests(unittest.TestCase):
    def test_ocr_noise_and_cut_slices(self):
        self.assertTrue(same_message(R("A", "I'm still here to fight"), R("A", "I'm still hero to fight")))
        self.assertTrue(same_message(R("A", "her zaman yiyecek tercih ederim odun"),
                                     R("A", "her zaman yiyecek tercih", cut="bottom")))
        self.assertFalse(same_message(R("A", "for me only 17"), R("B", "for me only 17")))
        self.assertFalse(same_message(R("A", "hello", side="self"), R("A", "hello")))


class TimelineTests(unittest.TestCase):
    def test_same_screen_twice_is_stored_once(self):
        t = ChatTimeline()
        screen = [R("A", "one"), R("B", "two"), R("A", "three")]
        self.assertEqual(t.ingest("Alliance → Chat", screen, 1), (3, 0))
        self.assertEqual(t.ingest("Alliance → Chat", screen, 2), (0, 3))
        self.assertEqual([e.seen for e in t.entries("Alliance → Chat")], [2, 2, 2])

    def test_new_messages_scroll_in_at_the_bottom(self):
        t = ChatTimeline()
        t.ingest("c", [R("A", "one"), R("B", "two"), R("A", "three")], 1)
        new, upd = t.ingest("c", [R("B", "two"), R("A", "three"), R("C", "four")], 2)
        self.assertEqual((new, upd), (1, 2))
        self.assertEqual([e.read.body for e in t.entries("c")], ["one", "two", "three", "four"])

    def test_scrolling_up_prepends_history(self):
        t = ChatTimeline()
        t.ingest("c", [R("B", "two"), R("A", "three")], 1)
        t.ingest("c", [R("Z", "zero"), R("A", "one"), R("B", "two")], 2)
        self.assertEqual([e.read.body for e in t.entries("c")], ["zero", "one", "two", "three"])

    def test_repeated_identical_messages_stay_separate(self):
        t = ChatTimeline()
        same = "Even with all the diamonds"
        t.ingest("p", [R("Cute", same), R("Cute", "fire 10"), R("Cute", same), R("Cute", same)], 1)
        t.ingest("p", [R("Cute", "fire 10"), R("Cute", same), R("Cute", same), R("Cute", "new one")], 2)
        self.assertEqual([e.read.body for e in t.entries("p")],
                         [same, "fire 10", same, same, "new one"])

    def test_cut_bubble_is_completed_when_fully_visible(self):
        t = ChatTimeline()
        t.ingest("c", [R("A", "one"), R("Z", "her zaman yiyecek tercih", cut="bottom")], 1)
        t.ingest("c", [R("A", "one"), R("Z", "her zaman yiyecek tercih ederim odun bulunuyor")], 2)
        last = t.entries("c")[-1].read
        self.assertEqual(last.cut, "")
        self.assertTrue(last.body.endswith("bulunuyor"))
        self.assertEqual(len(t.entries("c")), 2)

    def test_no_overlap_starts_a_new_block_marked_as_gap(self):
        t = ChatTimeline()
        t.ingest("c", [R("A", "one"), R("B", "two")], 1)
        t.ingest("c", [R("X", "far later"), R("Y", "even later")], 2)
        entries = t.entries("c")
        self.assertEqual(len(entries), 4)
        self.assertTrue(entries[2].after_gap)
        self.assertIn("możliwa luka", t.tail_text("c"))

    def test_channels_are_separate(self):
        t = ChatTimeline()
        t.ingest("World → Polski Chat", [R("A", "hej")], 1)
        t.ingest("Alliance → Chat", [R("A", "hej")], 1)
        self.assertEqual(t.total(), 2)


class OcrWithMemoryTests(unittest.TestCase):
    def test_language_hint_and_structured_reads(self):
        from peva.eyes.ocr import ocr_bubbles
        img = Image.new("RGB", (160, 40), (247, 244, 239))
        name = Image.new("RGB", (160, 16), (221, 215, 209))

        def fake(im, lang):
            if im.height < 100:                     # the (thin) nick crop, upscaled 4x = 64 px
                return {"text": "LV.26 ZAZAKHAN", "lines": []}
            return {"text": {"tr": "27 seviye karargah için", "en": "27 seviye karargah icin"}
                    .get(lang.split("-")[0], "?"), "lines": []}

        fake_mod = mock.Mock()
        fake_mod.recognize_pil_sync.side_effect = fake
        m = NickMemory()
        m.remember_language("LV.26 ZAZAKHAN", "tr")
        with mock.patch.dict(sys.modules, {"winocr": fake_mod}):
            out = ocr_bubbles([("other", name, img), ("other#image~bottom", name, img)], "en", ("tr",), m)
        self.assertEqual(len(out.messages), 2)
        first, second = out.messages
        self.assertEqual(first.body, "27 seviye karargah için")
        self.assertEqual(first.language, "tr")
        self.assertEqual(second.kind, "image")
        self.assertEqual(second.cut, "bottom")
        self.assertIn("obrazek", out.lines[1])


class LiveSessionPatternTests(unittest.TestCase):
    """Patterns seen in the live session of 17.11 (texts replaced)."""

    def test_short_replies_with_ocr_noise_still_align(self):
        t = ChatTimeline()
        t.ingest("c", [R("LV.26 Nat", "before the others come"), R("LV.28 OG Mo", ""),
                       R("LV.26 Nat", "holyyy"), R("LV.26 Nat", "omg")], 1)
        new, upd = t.ingest("c", [R("LV.26 Nat", "before the others come"), R("CVaaCOG Mo", "20."),
                                  R("LV.26 Nat", "hołYYY"), R("LV.26 Nat", "omg C"), R("LV.28 OG Mo", "")], 2)
        self.assertEqual((new, upd), (1, 4))
        self.assertEqual(len(t.entries("c")), 5)

    def test_cut_top_bubble_goes_above_a_missed_one(self):
        t = ChatTimeline()
        t.ingest("c", [R("A", "first message here"), R("B", "one"), R("C", "two")], 1)
        # next screen: something cut at the top, then the detector missed
        # "first message here", then the rest
        t.ingest("c", [R("", "end of an older long message", cut="top"), R("B", "one"), R("C", "two")], 2)
        bodies = [e.read.body for e in t.entries("c")]
        self.assertEqual(bodies, ["end of an older long message", "first message here", "one", "two"])

    def test_garbled_nick_over_same_long_text_is_not_a_new_message(self):
        t = ChatTimeline()
        t.ingest("c", [R("agnettc zebra", "Wow noone bothered!!"), R("B", "farming")], 1)
        new, _ = t.ingest("c", [R("agnetlc ze ra", "Wow noone bothered!!"), R("B", "farming")], 2)
        self.assertEqual(new, 0)

    def test_message_missing_in_the_middle_is_inserted_in_place(self):
        t = ChatTimeline()
        t.ingest("c", [R("A", "alpha"), R("C", "gamma one"), R("D", "delta two")], 1)
        t.ingest("c", [R("A", "alpha"), R("B", "beta was hidden"), R("C", "gamma one"), R("D", "delta two")], 2)
        self.assertEqual([e.read.body for e in t.entries("c")],
                         ["alpha", "beta was hidden", "gamma one", "delta two"])

    def test_bridging_screen_merges_two_blocks(self):
        t = ChatTimeline()
        t.ingest("c", [R("A", "one 1"), R("B", "two 2"), R("C", "three 3")], 1)
        t.ingest("c", [R("F", "six 6"), R("G", "seven 7"), R("H", "eight 8")], 2)      # jumped: gap
        self.assertTrue(any(e.after_gap for e in t.entries("c")))
        t.ingest("c", [R("B", "two 2"), R("C", "three 3"), R("D", "four 4"), R("E", "five 5"),
                       R("F", "six 6"), R("G", "seven 7")], 3)
        self.assertEqual([e.read.body for e in t.entries("c")],
                         ["one 1", "two 2", "three 3", "four 4", "five 5", "six 6", "seven 7", "eight 8"])
        self.assertFalse(any(e.after_gap for e in t.entries("c")))


class SecondLiveSessionTests(unittest.TestCase):
    """Patterns from the live session of 17.11 20:00 (texts replaced)."""

    def test_same_cut_slice_read_twice_is_one_entry(self):
        t = ChatTimeline()
        t.ingest("p", [R("", "number 20 for you. Call me the tamer!", cut="top"), R("D", "next one")], 1)
        new, _ = t.ingest("p", [R("", "number 20 for you. Call the tamer!", cut="top"), R("D", "next one")], 2)
        self.assertEqual(new, 0)

    def test_cut_bubble_side_guess_does_not_block_matching(self):
        t = ChatTimeline()
        t.ingest("w", [R("", "happy to tell you the basics", side="other", cut="top"), R("K", "plunder now")], 1)
        t.ingest("w", [R("LV.26 [X]OG PEva", "if you want, text me, happy to tell you the basics", side="self"),
                       R("K", "plunder now")], 2)
        e = t.entries("w")
        self.assertEqual(len(e), 2)
        self.assertEqual(e[0].read.side, "self")
        self.assertEqual(e[0].read.cut, "")

    def test_one_misread_letter_in_nick_and_garbled_card_nick(self):
        t = ChatTimeline()
        t.ingest("w", [BubbleRead("other", "1 'ruck S103.44M", "", kind="image"),
                       R("LV.24 [TK]Kramer boy", "if anyone still needs to plunder"),
                       R("LV.24 [TK]Kramer boy", "Empty Land [State 776 X:514 Y:423]")], 1)
        new, _ = t.ingest("w", [BubbleRead("other", "LV.25 [FR]Nubi02", "", kind="image"),
                                R("LV.24 [TK]Kramer boy", "if anyone still needs to plunder"),
                                R("LV.24 [TK]Kramcr boy", "Empty Land [State 776 X:514 Y:423]")], 2)
        self.assertEqual(new, 0)
        self.assertEqual(t.entries("w")[0].read.nick, "LV.25 [FR]Nubi02")

    def test_one_or_two_noise_chars_do_not_replace_the_text(self):
        t = ChatTimeline()
        t.ingest("c", [R("N", "before the others come"), R("N", "omg")], 1)
        t.ingest("c", [R("N", "before the others come"), R("N", "omg C")], 2)
        self.assertEqual(t.entries("c")[-1].read.body, "omg")


class EdgeOverlapTests(unittest.TestCase):
    def test_one_distinctive_message_at_the_edge_links_screens(self):
        t = ChatTimeline()
        t.ingest("a", [R("LV.26 Domy", "thanks x2 for that"), R("LV.27 D", ""), R("LV.28 Z", "Lucky one")], 1)
        # scrolled UP almost a full screen: only "thanks x2 for that" is on both
        t.ingest("a", [R("LV.26 Z", "older one"), R("LV.28 M", "older two"), R("LV.26 Domy", "thanks x2 for that")], 2)
        self.assertEqual([e.read.body for e in t.entries("a")],
                         ["older one", "older two", "thanks x2 for that", "", "Lucky one"])
        self.assertFalse(any(e.after_gap for e in t.entries("a")))

    def test_one_short_or_emoji_match_is_not_enough(self):
        t = ChatTimeline()
        t.ingest("a", [R("LV.26 A", "ok"), R("LV.27 B", "first known"), R("LV.28 C", "second known")], 1)
        t.ingest("a", [R("LV.26 X", "far away"), R("LV.28 Y", "much older"), R("LV.26 A", "ok")], 2)
        self.assertTrue(any(e.after_gap for e in t.entries("a")))


class LongMessageTests(unittest.TestCase):
    LONG = ("I was thinking about the previous war and honestly it was one of the funniest and most "
            "chaotic experiences I have had in this game. At some point I even joined their server "
            "because I wanted to see what they were saying and how they were organizing everything. "
            "Looking back at it now, it was actually pretty funny.")

    def test_start_and_end_slices_of_a_message_taller_than_the_chat_are_joined(self):
        start = self.LONG[:200]
        end = self.LONG[120:]
        t = ChatTimeline()
        t.ingest("p", [R("LV.27 D", "hello there friend"), R("LV.27 D", start, cut="bottom")], 1)
        t.ingest("p", [R("", end, cut="top"), R("LV.27 D", "short after")], 2)
        e = t.entries("p")
        self.assertEqual([x.read.cut for x in e], ["", "", ""])
        self.assertEqual(e[1].read.body, self.LONG)
        self.assertEqual(e[1].read.nick, "LV.27 D")
        self.assertEqual(e[2].read.body, "short after")


class ScrollOrderTests(unittest.TestCase):
    def test_unconnected_older_block_goes_above_by_scroll_position(self):
        t = ChatTimeline()
        t.ingest("a", [R("A", "newest one"), R("B", "newest two")], 1, pos=(1, 0.0))
        # scrolled far UP (pos grows) - nothing in common
        t.ingest("a", [R("C", "very old one"), R("D", "very old two")], 2, pos=(1, 900.0))
        bodies = [e.read.body for e in t.entries("a")]
        self.assertEqual(bodies, ["very old one", "very old two", "newest one", "newest two"])
        self.assertTrue(t.entries("a")[2].after_gap)        # unknown messages between
        self.assertFalse(t.entries("a")[0].after_gap)

    def test_middle_block_goes_between(self):
        t = ChatTimeline()
        t.ingest("a", [R("A", "newest one"), R("B", "newest two")], 1, pos=(1, 0.0))
        t.ingest("a", [R("C", "very old one"), R("D", "very old two")], 2, pos=(1, 900.0))
        t.ingest("a", [R("E", "middle one"), R("F", "middle two")], 3, pos=(1, 450.0))
        bodies = [e.read.body for e in t.entries("a")]
        self.assertEqual(bodies, ["very old one", "very old two", "middle one", "middle two",
                                  "newest one", "newest two"])

    def test_positions_from_another_visit_are_not_compared(self):
        t = ChatTimeline()
        t.ingest("a", [R("A", "newest one"), R("B", "newest two")], 1, pos=(1, 0.0))
        t.ingest("a", [R("C", "other visit"), R("D", "other visit two")], 2, pos=(2, 900.0))
        self.assertEqual(t.entries("a")[-1].read.body, "other visit two")    # appended, unknown order


class ScrollTrackerTests(unittest.TestCase):
    def test_scrolling_up_increases_position(self):
        import numpy as np
        from peva.eyes.scroll import ScrollTracker
        rng = np.random.default_rng(3)
        tall = np.full((900, 300, 3), 215, np.uint8)
        for y in range(0, 900, 45):                 # "bubbles" with "text"
            w = int(rng.integers(80, 260))
            tall[y + 5:y + 35, 20:20 + w] = 245
            tall[y + 12:y + 28:4, 30:10 + w] = 60
        tr = ScrollTracker()
        for top in (400, 370, 330, 300, 340):
            tr.update(Image.fromarray(tall[top:top + 450]), "Alliance")
        epoch, pos = tr.stamp
        self.assertAlmostEqual(pos, 60.0, delta=4.0)    # up 30+40+30, then down 40
        tr.update(Image.fromarray(tall[0:450]), "World")
        self.assertEqual(tr.stamp, (epoch + 1, 0.0))


class CollapseRepeatsTests(unittest.TestCase):
    def test_same_message_twice_in_a_row_is_shown_once(self):
        from peva.eyes.chat_memory import BubbleRead, TimelineEntry, collapse_repeats
        def e(side, body):
            return TimelineEntry(BubbleRead(side, None, body), 1.0, 1.0)
        es = [e("other", "on chaotic day?"), e("self", "Yep, that's the one. Just stay calm."),
              e("self", "Yep, that's the one. Just stay calm"), e("other", "ok"), e("self", "ok")]
        self.assertEqual([x.read.body for x in collapse_repeats(es)],
                         ["on chaotic day?", "Yep, that's the one. Just stay calm.", "ok", "ok"])
