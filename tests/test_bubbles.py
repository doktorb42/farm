"""Bubble layout detection: every cosmetic skin, author side, names, times."""
import time
import unittest
from pathlib import Path

from PIL import Image

from peva.eyes.bubbles import detect_bubbles
from tests.synthetic import SKINS, chat_list

FIX = Path(__file__).parent / "fixtures" / "bubble_skins"


def overlaps(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0, min(ay + ah, by + bh) - max(ay, by))
    return ix * iy / float(min(aw * ah, bw * bh))


class RealSkinSampleTests(unittest.TestCase):
    """Real crops sent by the user (neutral text 'Hello, my friend!')."""

    def test_each_skin_gives_exactly_one_bubble(self):
        files = sorted(FIX.glob("*.png"))
        self.assertEqual(len(files), 6)
        for f in files:
            with self.subTest(skin=f.stem):
                lay = detect_bubbles(Image.open(f), scale_hint=1.0)
                self.assertEqual(len(lay.bubbles), 1, lay)
                b = lay.bubbles[0].box
                self.assertGreater(b.w, 150)
                self.assertTrue(25 <= b.h <= 60, b)


class SyntheticConversationTests(unittest.TestCase):
    def test_all_skins_sides_names_and_times(self):
        msgs = [("time", "11-04 00:35")]
        for i, skin in enumerate(SKINS):
            msgs.append(("self" if i % 2 else "other", skin, f"message {i}"))
            if i == 2:
                msgs.append(("time", "11-04 00:42"))
        img, truth = chat_list(msgs, h=700)
        lay = detect_bubbles(img, scale_hint=1.0)       # drawn at native 720p scale
        want = [t for t in truth if t[0] == "bubble"]
        self.assertEqual(len(lay.bubbles), len(want))
        for b, t in zip(lay.bubbles, want):
            box = (b.box.x, b.box.y, b.box.w, b.box.h)
            self.assertGreater(overlaps(box, t[2]), 0.8, (box, t))
            self.assertEqual(b.side, t[1])
            self.assertIsNotNone(b.name_box, b)
            self.assertLess(b.name_box.bottom, b.box.y + 3)
        self.assertEqual(len(lay.times), 2)

    def test_empty_chat_has_no_bubbles(self):
        img = Image.new("RGB", (530, 540), (221, 215, 209))
        lay = detect_bubbles(img)
        self.assertEqual(lay.bubbles, ())
        self.assertIn("brak dymków w obszarze", lay.notes)

    def test_fast_enough(self):
        img, _ = chat_list([("other", "white", "hi")] * 8, h=700)
        t = time.perf_counter()
        detect_bubbles(img)
        self.assertLess((time.perf_counter() - t) * 1000, 200)


if __name__ == "__main__":
    unittest.main()


class PipelineBubbleTests(unittest.TestCase):
    def test_layout_and_per_bubble_ocr(self):
        import sys
        from unittest import mock
        from peva.eyes.ocr import ocr_bubbles
        from peva.eyes.pipeline import EyePipeline, FrameView
        from peva.eyes.state import EyeState, LinkStatus
        from peva.eyes.vision import EyeCalibration, Rect
        from tests.synthetic import render
        from tests.test_scene_robustness import BUTTON, CLOSE
        cal = EyeCalibration()
        cal.set_landmark("BAZA", BUTTON, render("BAZA"))
        cal.set_landmark("CZAT", CLOSE, render("CZAT"))
        cal.set_region("TEXT", Rect(0.0, 0.14, 0.6, 0.8), (960, 540), "CZAT")
        p = EyePipeline(cal, analysis_interval=0.0)
        p.reset(1)
        good = dict(link=LinkStatus.OK, binding_verified=True, capture_running=True,
                    capture_error="", minimized=False)
        snap = p.tick(now=10.0, frame=FrameView(render("CZAT", chat_lines=3), 10.0, 1, True), **good)
        self.assertIs(snap.status.state, EyeState.READY)
        self.assertEqual(len(snap.chat_layout.bubbles), 3)
        items = p.bubble_crops(10.1)
        self.assertEqual(len(items), 3)
        fake = mock.Mock()
        fake.recognize_pil_sync.side_effect = lambda img, lang: {"text": f"t{img.width}", "lines": []}
        with mock.patch.dict(sys.modules, {"winocr": fake}):
            out = ocr_bubbles(items, "en")
        self.assertEqual(len(out.lines), 3)
        self.assertTrue(all(line.startswith(("[rozmówca]", "[PEva]", "[?]")) for line in out.lines), out.lines)
        # base screen: no layout
        snap = p.tick(now=11.0, frame=FrameView(render("BAZA"), 11.0, 1, True), **good)
        self.assertIsNone(snap.chat_layout)
        self.assertEqual(p.bubble_crops(11.1), [])


class IconRejectionTests(unittest.TestCase):
    def test_comment_and_square_icons_are_not_bubbles(self):
        import numpy as np
        import cv2
        import numpy as np
        arr = np.full((200, 330, 3), (221, 215, 209), np.uint8)
        # "..." comment button: light rounded square with three dots
        cv2.rectangle(arr, (280, 40), (310, 70), (250, 250, 250), -1)
        for x in (288, 295, 302):
            cv2.circle(arr, (x, 55), 2, (80, 80, 80), -1)
        # handshake-like square icon with a dark outline
        cv2.rectangle(arr, (280, 120), (311, 151), (240, 200, 120), -1)
        cv2.rectangle(arr, (283, 123), (308, 148), (60, 40, 20), 2)
        # a real short bubble "ok"
        cv2.rectangle(arr, (70, 120), (125, 150), (250, 250, 250), -1)
        cv2.putText(arr, "ok", (82, 141), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (40, 40, 40), 2)
        lay = detect_bubbles(Image.fromarray(arr), scale_hint=1.0)
        self.assertEqual(len(lay.bubbles), 1, lay.bubbles)
        self.assertLess(lay.bubbles[0].box.x, 100)


def _one_bubble(extra):
    """One 'other' bubble with a nick row above it; `extra(arr)` adds the
    decoration under test. Returns (layout, nick_row_y_range)."""
    import cv2
    import numpy as np
    arr = np.full((200, 400, 3), (221, 215, 209), np.uint8)
    arr[40:80, 8:48] = np.random.default_rng(1).integers(40, 255, (40, 40, 3), dtype=np.uint8)
    cv2.putText(arr, "LV.28 Cute Face", (90, 52), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (70, 60, 50), 1)
    cv2.rectangle(arr, (70, 62), (300, 112), (247, 244, 239), -1)
    cv2.putText(arr, "Even with all the diamonds", (80, 92), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (50, 50, 50), 1)
    extra(arr)
    return detect_bubbles(Image.fromarray(arr), scale_hint=1.0), (42, 54)


class NickRowRobustnessTests(unittest.TestCase):
    def assert_nick(self, lay, rows):
        self.assertEqual(len(lay.bubbles), 1, lay)
        n = lay.bubbles[0].name_box
        self.assertIsNotNone(n)
        self.assertLessEqual(n.x, 95, n)                 # starts at the nick, not at the art
        self.assertGreaterEqual(n.x + n.w, 170, n)       # covers the whole name (ends ~176)
        self.assertTrue(rows[0] - 4 <= n.y <= rows[0] + 4, n)

    def test_sticker_art_poking_above_bubble_is_not_the_nick(self):
        import cv2
        import numpy as np

        def art(a):   # dark solid blob (character's hat) above the bubble's right end
            cv2.ellipse(a, (265, 66), (22, 12), 0, 0, 360, (40, 35, 45), -1)
        self.assert_nick(*_one_bubble(art))

    def test_ornament_tail_glued_to_nick_bracket(self):
        import cv2
        import numpy as np

        def tail(a):  # thin curl from the end of the nick down to the bubble corner
            cv2.line(a, (175, 42), (181, 76), (90, 60, 40), 2)
        self.assert_nick(*_one_bubble(tail))

    def test_card_top_edge_under_the_nick(self):
        import cv2
        import numpy as np

        def card(a):  # share card: dark header bar touching the nick row
            cv2.rectangle(a, (70, 54), (300, 61), (90, 70, 50), -1)
            cv2.line(a, (70, 53), (300, 53), (90, 70, 50), 1)
        self.assert_nick(*_one_bubble(card))


class PartialBubbleTests(unittest.TestCase):
    def test_bubble_cut_by_area_edges_is_partial_and_cut_nick_dropped(self):
        import cv2
        import numpy as np
        import numpy as np
        arr = np.full((200, 400, 3), (221, 215, 209), np.uint8)
        # top: nick row cut in half + bubble below it
        cv2.putText(arr, "LV.27 OG MotaX", (90, 5), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (70, 60, 50), 1)
        cv2.rectangle(arr, (70, 12), (300, 50), (247, 244, 239), -1)
        cv2.putText(arr, "Oh my God", (80, 36), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (50, 50, 50), 1)
        # bottom: bubble running off the area
        cv2.putText(arr, "LV.26 ZAZAKHAN", (90, 160), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (70, 60, 50), 1)
        cv2.rectangle(arr, (70, 170), (300, 199), (247, 244, 239), -1)
        cv2.putText(arr, "her zaman yiyecek", (80, 192), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (50, 50, 50), 1)
        lay = detect_bubbles(Image.fromarray(arr), scale_hint=1.0)
        self.assertEqual(len(lay.bubbles), 2, lay)
        top, bottom = lay.bubbles
        self.assertEqual(top.cut, "")
        self.assertIsNone(top.name_box)
        self.assertEqual(bottom.cut, "bottom")
        self.assertIsNotNone(bottom.name_box)

    def test_empty_body_and_partial_are_marked_in_ocr_text(self):
        import sys
        from unittest import mock
        from peva.eyes.ocr import ocr_bubbles
        img = Image.new("RGB", (120, 40), (247, 244, 239))
        fake = mock.Mock()
        fake.recognize_pil_sync.side_effect = lambda im, lang: {"text": "", "lines": []}
        with mock.patch.dict(sys.modules, {"winocr": fake}):
            out = ocr_bubbles([("other~top", None, img), ("other~bottom", None, img)], "en")
        self.assertIn("brak tekstu", out.lines[0])
        self.assertIn("ucięty u góry", out.lines[0])
        self.assertIn("ucięty u dołu", out.lines[1])
        self.assertTrue(out.lines[0].startswith("[rozmówca]"))


class CutDirectionTests(unittest.TestCase):
    def test_top_cut_bubble_says_top(self):
        import cv2
        import numpy as np
        import numpy as np
        arr = np.full((200, 400, 3), (221, 215, 209), np.uint8)
        # bubble running off the TOP edge: its text line is sliced at row 0
        cv2.rectangle(arr, (70, 0), (300, 30), (247, 244, 239), -1)
        cv2.putText(arr, "nun sure isteniyor bilen", (80, 6), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (50, 50, 50), 1)
        cv2.putText(arr, "varmi?", (80, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (50, 50, 50), 1)
        cv2.putText(arr, "LV.27 DOKTORB", (90, 70), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (70, 60, 50), 1)
        cv2.rectangle(arr, (70, 80), (300, 120), (247, 244, 239), -1)
        cv2.putText(arr, "ye this helped", (80, 106), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (50, 50, 50), 1)
        lay = detect_bubbles(Image.fromarray(arr), scale_hint=1.0)
        self.assertEqual([b.cut for b in lay.bubbles], ["top", ""], lay)


class SharedImageTests(unittest.TestCase):
    def test_screenshot_under_a_nick_is_an_image_message(self):
        import cv2
        import numpy as np
        import numpy as np
        rng = np.random.default_rng(5)
        arr = np.full((300, 400, 3), (221, 215, 209), np.uint8)
        arr[20:60, 8:48] = rng.integers(40, 255, (40, 40, 3), dtype=np.uint8)       # avatar
        cv2.putText(arr, "LV.27 DOKTORB", (90, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (70, 60, 50), 1)
        # shared screenshot: rows of coloured tiles on a dark-green card
        arr[42:130, 70:200] = (90, 140, 90)
        for k in range(3):
            for t in range(4):
                arr[48 + 27 * k:68 + 27 * k, 76 + 30 * t:100 + 30 * t] = rng.integers(40, 230, 3)
        cv2.putText(arr, "LV.27 DOKTORB", (90, 162), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (70, 60, 50), 1)
        cv2.rectangle(arr, (70, 172), (300, 210), (247, 244, 239), -1)
        cv2.putText(arr, "good job everyone", (80, 196), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (50, 50, 50), 1)
        lay = detect_bubbles(Image.fromarray(arr), scale_hint=1.0)
        kinds = [b.kind for b in lay.bubbles]
        self.assertEqual(kinds, ["image", "message"], lay)
        img = lay.bubbles[0]
        self.assertIsNotNone(img.name_box)
        self.assertEqual(img.side, "other")


class OneGlyphMessageTests(unittest.TestCase):
    def test_question_mark_bubble_is_a_message(self):
        """A lone "?" from the other person was dropped (live 23.11)."""
        import cv2
        import numpy as np
        arr = np.full((540, 332, 3), (221, 215, 209), np.uint8)
        cv2.rectangle(arr, (70, 320), (115, 354), (247, 235, 217), -1)          # small light bubble
        cv2.rectangle(arr, (70, 320), (115, 354), (120, 80, 50), 2)
        cv2.putText(arr, "?", (84, 346), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (40, 30, 25), 2)
        cv2.putText(arr, "LV.27 DOKTORB", (100, 310), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (60, 60, 70), 1)
        cv2.rectangle(arr, (8, 295), (60, 350), (90, 60, 140), -1)               # avatar
        lay = detect_bubbles(Image.fromarray(arr))
        self.assertEqual([(b.side, b.kind) for b in lay.bubbles], [("other", "message")])


class BottomStubTests(unittest.TestCase):
    def test_newest_bubble_cut_low_at_the_bottom_is_seen_as_cut(self):
        """Only ~23 px of the newest bubble visible above the input bar: it was
        dropped as 'too small', so PEva thought her message was the last (live 23.11)."""
        import cv2
        import numpy as np
        arr = np.full((540, 332, 3), (221, 215, 209), np.uint8)
        cv2.rectangle(arr, (8, 470), (60, 540), (90, 60, 140), -1)                # avatar
        cv2.putText(arr, "LV.27 DOKTORB", (100, 488), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (60, 60, 70), 1)
        cv2.rectangle(arr, (70, 497), (265, 540), (247, 235, 217), -1)            # bubble running off
        cv2.putText(arr, "but I want rose from you", (78, 520), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (40, 30, 25), 1)
        img = Image.fromarray(arr[:, :, :]).crop((0, 0, 332, 520 + 2))
        lay = detect_bubbles(img)
        self.assertTrue(lay.bubbles)
        last = max(lay.bubbles, key=lambda b: b.box.y)
        self.assertEqual((last.side, last.cut), ("other", "bottom"))


class MoreBelowArrowTests(unittest.TestCase):
    def test_grey_blue_chevron_bottom_right(self):
        import cv2
        import numpy as np
        from peva.eyes.bubbles import more_below_arrow
        arr = np.full((540, 332, 3), (221, 215, 209), np.uint8)
        self.assertFalse(more_below_arrow(arr))
        pts = np.array([[300, 500], [308, 510], [316, 500], [316, 505], [308, 514], [300, 505]], np.int32)
        cv2.fillPoly(arr, [pts], (180, 187, 206))
        self.assertTrue(more_below_arrow(arr))


class TimeBelowTests(unittest.TestCase):
    def test_time_line_under_last_bubble_means_more_below(self):
        from peva.eyes.bubbles import Box, Bubble, time_after_last
        b = [Bubble(Box(70, 400, 120, 34), "other", (250, 240, 230))]
        self.assertTrue(time_after_last(b, (Box(150, 474, 38, 11),)))
        self.assertFalse(time_after_last(b, (Box(150, 360, 38, 11),)))
