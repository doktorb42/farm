"""Where is PEva inside the chat? Active tab + Private/Group sub-tab."""
import json
import unittest

import numpy as np
from PIL import Image

from peva.eyes.pipeline import EyePipeline, FrameView
from peva.eyes.state import EyeState, LinkStatus
from peva.eyes.vision import (CHAT_SUBTABS, CHAT_TABS, EyeCalibration, Rect, TabBar, Region,
                              detect_active_tab, detect_chat_location)
from tests.synthetic import SUBTABS, TABS, bar_rect, render
from tests.test_scene_robustness import BUTTON, CLOSE


def calibrated() -> EyeCalibration:
    cal = EyeCalibration()
    cal.set_landmark("BAZA", BUTTON, render("BAZA"))
    cal.set_landmark("CZAT", CLOSE, render("CZAT", tab="World"))
    cal.set_tab_bar("TABS", bar_rect("tabs"), render("CZAT", tab="World"))
    cal.set_tab_bar("SUBTABS", bar_rect("sub"), render("CZAT", tab="Private Chat", subtab="Private Chat"))
    return cal


class TabDetectionTests(unittest.TestCase):
    def test_labels_match_game(self):
        self.assertEqual(CHAT_TABS, TABS)
        self.assertEqual(CHAT_SUBTABS, SUBTABS)

    def test_every_tab_recognised(self):
        cal = calibrated()
        for tab in TABS:
            with self.subTest(tab=tab):
                loc = detect_chat_location(render("CZAT", tab=tab), cal)
                self.assertEqual(loc.tab, tab)

    def test_subtab_only_under_private_chat(self):
        cal = calibrated()
        for sub in SUBTABS:
            loc = detect_chat_location(render("CZAT", tab="Private Chat", subtab=sub), cal)
            self.assertEqual((loc.tab, loc.subtab), ("Private Chat", sub))
        self.assertIsNone(detect_chat_location(render("CZAT", tab="World"), cal).subtab)

    def test_open_conversation_bubble_is_not_group_chat(self):
        """Inside a conversation the switch row holds messages; a green bubble
        on the right made it look like a highlighted 'Group Chat' and the eyes
        stopped reading (live 23.11)."""
        import cv2
        cal = calibrated()
        img = render("CZAT", tab="Private Chat")
        arr = np.asarray(img).copy()
        r = cal.chat_subtabs.region.rect
        W, H = img.size
        x0, y0, w, h = int(r.x * W), int(r.y * H), int(r.w * W), int(r.h * H)
        cv2.rectangle(arr, (x0, y0), (x0 + w, y0 + h), (200, 196, 190), -1)       # chat background
        cv2.rectangle(arr, (x0 + int(0.62 * w), y0 + 2), (x0 + int(0.85 * w), y0 + h - 2),
                      (160, 220, 150), -1)                                         # green "hello" bubble
        loc = detect_chat_location(Image.fromarray(arr), cal)
        self.assertEqual((loc.tab, loc.subtab), ("Private Chat", None))

    def test_other_size_same_shape(self):
        cal = calibrated()
        loc = detect_chat_location(render("CZAT", 1280, 720, tab="Alliance"), cal)
        self.assertEqual(loc.tab, "Alliance")

    def test_no_highlight_is_unknown(self):
        flat = np.full((30, 500, 3), (170, 160, 140), np.uint8)
        bar = TabBar(Region(Rect(0, 0, 1, 1), 500 / 30, "CZAT"), CHAT_TABS)
        self.assertIsNone(detect_active_tab(Image.fromarray(flat), bar).label)
        pair = TabBar(Region(Rect(0, 0, 1, 1), 500 / 30, "CZAT"), CHAT_SUBTABS)
        self.assertIsNone(detect_active_tab(Image.fromarray(flat), pair).label)

    def test_calibration_refuses_bar_without_highlight(self):
        cal = EyeCalibration()
        with self.assertRaises(ValueError):
            cal.set_tab_bar("TABS", Rect(0.45, 0.02, 0.3, 0.05), render("CZAT", tab="World"))  # flat header
        with self.assertRaises(ValueError):
            cal.set_tab_bar("XYZ", bar_rect("tabs"), render("CZAT", tab="World"))

    def test_json_roundtrip_and_tamper(self):
        data = calibrated().to_json()
        loaded = EyeCalibration.from_json(json.loads(json.dumps(data)))
        self.assertEqual(detect_chat_location(render("CZAT", tab="Duel"), loaded).tab, "Duel")
        data["chat_tabs"]["labels"] = ["A", "B"]
        with self.assertRaises(ValueError):
            EyeCalibration.from_json(data)
        cleared = calibrated()
        cleared.clear()
        self.assertIsNone(cleared.chat_tabs)


class ChatLocationPipelineTests(unittest.TestCase):
    GOOD = dict(link=LinkStatus.OK, binding_verified=True, capture_running=True,
                capture_error="", minimized=False)

    def tick(self, p, t, img, **kw):
        return p.tick(now=t, frame=FrameView(img, t, 1, kw.pop("crop", True), img.size), **{**self.GOOD, **kw})

    def setUp(self):
        self.p = EyePipeline(calibrated(), analysis_interval=0.0)
        self.p.reset(1)

    def test_location_variable(self):
        snap = self.tick(self.p, 10.0, render("CZAT", tab="Private Chat", subtab="Group Chat"))
        self.assertIs(snap.status.state, EyeState.READY)
        self.assertEqual(snap.chat_location.tab, "Private Chat")
        self.assertEqual(snap.chat_location.subtab, "Group Chat")
        self.assertEqual(snap.chat_location.text(), "Private Chat → Group Chat")

    def test_no_location_outside_chat_or_when_stale(self):
        self.assertIsNone(self.tick(self.p, 10.0, render("BAZA")).chat_location)
        self.tick(self.p, 11.0, render("CZAT", tab="World"))
        stale = self.p.tick(now=20.0, frame=FrameView(render("CZAT", tab="World"), 11.0, 1, True),
                            **self.GOOD)
        self.assertIs(stale.status.state, EyeState.STALE)
        self.assertIsNone(stale.chat_location)

    def test_unverified_crop_gives_no_location(self):
        self.assertIsNone(self.tick(self.p, 10.0, render("CZAT", tab="World"), crop=False).chat_location)


if __name__ == "__main__":
    unittest.main()


class ChannelSubtabTests(unittest.TestCase):
    """World -> World | Polski Chat, Alliance -> Chat | Notice: fixed place
    under the tab row (measured on the user's frames), no extra calibration."""

    def frame(self, tab, channel_active):
        import cv2
        img = np.asarray(render("CZAT", tab=tab)).copy()
        cal = calibrated()
        from peva.eyes.vision import channel_bar
        bar = channel_bar(cal, tab)
        x0, y0, x1, y1 = bar.region.rect.bounds(960, 540)
        mid = (x0 + x1) // 2
        for i, (a, b) in enumerate(((x0, mid), (mid, x1))):
            col = (240, 170, 60) if i == channel_active else (200, 198, 195)
            cv2.rectangle(img, (a + 1, y0), (b - 2, y1 - 1), col, -1)
        return Image.fromarray(img), cal

    def test_world_and_alliance_channels(self):
        for tab, labels in (("World", ("World", "Polski Chat")), ("Alliance", ("Chat", "Notice"))):
            for i, label in enumerate(labels):
                with self.subTest(tab=tab, channel=label):
                    img, cal = self.frame(tab, i)
                    loc = detect_chat_location(img, cal)
                    self.assertEqual((loc.tab, loc.subtab), (tab, label))
                    self.assertEqual(loc.text(), f"{tab} → {label}")


class ChannelLanguageTests(unittest.TestCase):
    def test_pick_language_only_if_installed(self):
        from peva.eyes.ocr import pick_language
        mapping = {"Polski Chat": "pl"}
        self.assertEqual(pick_language("World → Polski Chat", "en", mapping, ["en-US", "pl"]), "pl")
        self.assertEqual(pick_language("World → Polski Chat", "en", mapping, ["en-US"]), "en")
        self.assertEqual(pick_language("World → World", "en", mapping, ["en-US", "pl"]), "en")
        self.assertEqual(pick_language(None, "en", mapping, ["pl"]), "en")

    def test_foreign_letters_trigger(self):
        from peva.eyes.ocr import has_foreign_letters
        self.assertTrue(has_foreign_letters("mesela düsün ki", "en"))
        self.assertFalse(has_foreign_letters("zażółć gęślą", "pl"))
        self.assertFalse(has_foreign_letters("hello there", "en"))

    def test_turkish_pack_preferred_for_turkish_text(self):
        import sys
        from unittest import mock
        from peva.eyes.ocr import ocr_best
        eng = mock.Mock()
        texts = {"en": "mesela düsün ki bizim ittifak yaktl", "tr-TR": "mesela düşün ki bizim ittifak yaktı",
                 "pl": "mesela düsün ki bizim ittifak yaktl"}
        eng.recognize_pil_sync.side_effect = lambda img, lang: {"text": texts[lang], "lines": []}
        with mock.patch.dict(sys.modules, {"winocr": eng}):
            out = ocr_best(Image.new("RGB", (100, 30)), "en", ("pl", "tr-TR"))
        self.assertEqual(out.language, "tr-TR")
        self.assertIn("düşün", out.text)


class SwitchingTabsTests(ChatLocationPipelineTests):
    """User report 23.11: switching from a conversation to Alliance mixed the chats."""

    def test_location_must_be_stable_before_auto_ocr(self):
        self.tick(self.p, 10.0, render("CZAT", tab="World"))
        self.assertFalse(self.p.location_stable(10.2))
        self.assertTrue(self.p.location_stable(11.1))
        self.tick(self.p, 12.0, render("CZAT", tab="Alliance"))          # switched
        self.assertFalse(self.p.location_stable(12.5))
        self.tick(self.p, 12.6, render("CZAT", tab="Alliance"))
        self.assertTrue(self.p.location_stable(13.1))

    def test_bubble_crops_come_from_the_analysed_frame_not_a_newer_one(self):
        cal = self.p.calibration
        cal.set_region("TEXT", Rect(0.0, 0.12, 0.6, 0.85), (960, 540), "CZAT")
        img = render("CZAT", tab="World", chat_lines=3)
        self.tick(self.p, 10.0, img)
        if not self.p.chat_layout or not self.p.chat_layout.bubbles:
            self.skipTest("no bubbles in synthetic frame")
        before = self.p.bubble_crops(10.1)
        # a NEWER frame arrives (other tab) but is not analysed yet
        self.p.last_image = render("CZAT", tab="Alliance", chat_lines=0)
        self.p.last_image_time = 10.2
        after = self.p.bubble_crops(10.3)
        self.assertEqual([b[2].tobytes() for b in before], [b[2].tobytes() for b in after])


class ChannelForTests(unittest.TestCase):
    def test_private_chat_is_split_per_person_and_never_guessed(self):
        from peva.eyes.chat_memory import BubbleRead as B
        from peva.ui import channel_for
        self.assertEqual(channel_for("Alliance → Chat", [B("other", "LV.2 X", "hi")]), "Alliance → Chat")
        self.assertEqual(channel_for("Private Chat", [B("other", "LV.27 [HVAU]DOKTORB", "hi"),
                                                      B("self", "LV.26 PEva", "yo")]), "Private Chat · DOKTORB")
        self.assertIsNone(channel_for("Private Chat", [B("self", "LV.26 PEva", "yo")]))
        self.assertIsNone(channel_for("Private Chat", [B("other", "LV.2 A", "a"), B("other", "LV.2 B", "b")]))
        self.assertIsNone(channel_for("—", [B("other", "LV.2 A", "a")]))


class AutoReadTests(unittest.TestCase):
    """User report 23.11: sometimes a new message was not read."""

    def fake(self, results):
        from types import SimpleNamespace
        calls = []

        def request(now, kind):
            calls.append(now)
            return results.pop(0) if results else True
        w = SimpleNamespace(auto_ocr=SimpleNamespace(get=lambda: True), ocr_pending_since=None,
                            last_auto_read=0.0, request_ocr=request, REREAD_CHAT_S=5.0)
        return w, calls

    def snap(self, wanted=False, chat=True):
        from types import SimpleNamespace
        return SimpleNamespace(ocr_wanted=wanted, status=SimpleNamespace(ready=True),
                               chat_layout=object() if chat else None, chat_location=object() if chat else None)

    def test_wanted_read_is_retried_until_it_starts(self):
        from peva.ui import PlayerWindow
        w, calls = self.fake([False, False, True])       # busy, rate limit, then OK
        PlayerWindow.auto_read(w, self.snap(wanted=True), 100.0)
        PlayerWindow.auto_read(w, self.snap(), 100.6)
        PlayerWindow.auto_read(w, self.snap(), 101.2)
        self.assertEqual(calls, [100.0, 100.6, 101.2])
        self.assertIsNone(w.ocr_pending_since)
        PlayerWindow.auto_read(w, self.snap(), 101.8)    # nothing pending, re-read not due yet
        self.assertEqual(len(calls), 3)

    def test_open_chat_is_reread_periodically_without_change_event(self):
        from peva.ui import PlayerWindow
        w, calls = self.fake([])
        w.last_auto_read = 100.0
        PlayerWindow.auto_read(w, self.snap(), 103.0)
        self.assertEqual(calls, [])
        PlayerWindow.auto_read(w, self.snap(), 105.1)
        self.assertEqual(calls, [105.1])
        PlayerWindow.auto_read(w, self.snap(chat=False), 200.0)   # not in a chat view: no re-read
        self.assertEqual(calls, [105.1])
