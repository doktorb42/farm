"""End-to-end (offline) Eyes pipeline: freshness gate -> scene -> ROI -> OCR intent."""
import unittest

from peva.eyes.pipeline import EyePipeline, FrameView
from peva.eyes.state import EyeState, LinkStatus
from peva.eyes.vision import EyeCalibration, Rect
from tests.synthetic import render
from tests.test_scene_robustness import BUTTON, CLOSE

CHAT_ROI = Rect(0.0, 0.12, 0.6, 0.85)
BADGE_ROI = Rect(10 / 960, (540 - 75) / 540, 70 / 960, 70 / 540)


def make_pipeline(with_regions=True) -> EyePipeline:
    cal = EyeCalibration()
    cal.set_landmark("BAZA", BUTTON, render("BAZA"))
    cal.set_landmark("MAPA", BUTTON, render("MAPA"))
    cal.set_landmark("CZAT", CLOSE, render("CZAT"))
    if with_regions:
        cal.set_region("TEXT", CHAT_ROI, (960, 540), "CZAT")
        cal.set_region("BADGE", BADGE_ROI, (960, 540), "BAZA")
    p = EyePipeline(cal, stale_after=3.0, analysis_interval=0.5)
    p.reset(generation=1)
    return p


GOOD = dict(link=LinkStatus.OK, binding_verified=True, capture_running=True,
            capture_error="", minimized=False)


def tick(p, now, image, sampled=None, session=1, verified_crop=True, **kw):
    frame = FrameView(image, now if sampled is None else sampled, session, verified_crop)
    return p.tick(now=now, frame=frame, **{**GOOD, **kw})


class PipelineTests(unittest.TestCase):
    def test_ready_on_fresh_recognised_frame(self):
        p = make_pipeline()
        snap = tick(p, 10.0, render("BAZA"))
        self.assertIs(snap.status.state, EyeState.READY)
        self.assertEqual(snap.scene.label, "BAZA")
        self.assertTrue(snap.analysed)

    def test_stale_frame_blocks_analysis_and_forgets_pixels(self):
        p = make_pipeline()
        tick(p, 10.0, render("BAZA"))
        snap = tick(p, 14.0, render("BAZA"), sampled=10.0)       # 4 s old
        self.assertIs(snap.status.state, EyeState.STALE)
        self.assertFalse(snap.analysed)
        self.assertIsNone(snap.scene)
        self.assertIsNone(p.last_image)
        crop, why = p.text_crop_for_ocr(14.0)
        self.assertIsNone(crop)

    def test_minimized_blocks_even_with_recent_frame(self):
        p = make_pipeline()
        snap = tick(p, 10.0, render("BAZA"), minimized=True)
        self.assertIs(snap.status.state, EyeState.MINIMIZED)
        self.assertFalse(snap.analysed)

    def test_frame_from_previous_binding_is_ignored(self):
        p = make_pipeline()
        snap = tick(p, 10.0, render("BAZA"), session=0)
        self.assertIs(snap.status.state, EyeState.STALE)
        self.assertFalse(snap.analysed)

    def test_unverified_binding_or_ambiguity(self):
        p = make_pipeline()
        self.assertIs(tick(p, 10.0, render("BAZA"), binding_verified=False).status.state, EyeState.NO_WINDOW)
        self.assertIs(tick(p, 11.0, render("BAZA"), link=LinkStatus.AMBIGUOUS).status.state, EyeState.AMBIGUOUS)

    def test_popup_is_unrecognized(self):
        p = make_pipeline()
        snap = tick(p, 10.0, render("POPUP"))
        self.assertIs(snap.status.state, EyeState.UNRECOGNIZED)
        self.assertIsNone(snap.badge)

    def test_no_calibration_state(self):
        p = EyePipeline(EyeCalibration())
        p.reset(1)
        self.assertIs(tick(p, 10.0, render("BAZA")).status.state, EyeState.CALIBRATION_REQUIRED)

    def test_badge_only_on_its_scene(self):
        p = make_pipeline()
        snap = tick(p, 10.0, render("BAZA", badge=True))
        self.assertTrue(snap.badge.potential_red_signal)
        snap = tick(p, 11.0, render("MAPA", badge=True))
        self.assertIsNone(snap.badge)
        self.assertIn("BAZA", snap.badge_note)

    def test_fixed_shape_other_aspect_is_wrong_size(self):
        p = make_pipeline()
        for size in ((1600, 700), (800, 600), (1100, 540)):
            with self.subTest(size=size):
                snap = tick(p, 10.0, render("CZAT", *size))
                self.assertIs(snap.status.state, EyeState.WRONG_SIZE)
                self.assertFalse(snap.analysed)
                self.assertIsNone(snap.scene)
                self.assertIsNone(p.last_image)

    def test_same_shape_any_size_is_accepted(self):
        """Regression (user report 16.11): exact-pixel lock failed after
        minimise/restore. Same aspect at another size must keep working."""
        p = make_pipeline()
        t = 10.0
        for size in ((1280, 720), (1920, 1080), (964, 540), (960, 540)):
            with self.subTest(size=size):
                t += 1
                snap = tick(p, t, render("CZAT", *size))
                self.assertIs(snap.status.state, EyeState.READY, snap.status)
                self.assertEqual(snap.scene.label, "CZAT")

    def test_too_small_window_rejected(self):
        p = make_pipeline()
        self.assertIs(tick(p, 10.0, render("BAZA", 400, 225)).status.state, EyeState.WRONG_SIZE)

    def test_unlocked_calibration_other_aspect_requires_recalibration(self):
        p = make_pipeline()
        p.calibration.content_size = None
        snap = tick(p, 10.0, render("CZAT", 1600, 700))
        self.assertIs(snap.status.state, EyeState.CALIBRATION_REQUIRED)
        self.assertIn("proporcjach", snap.status.reason)
        self.assertIsNone(snap.scene)

    def test_old_v2_calibration_adopts_size_only_with_matching_aspect(self):
        p = make_pipeline()
        p.calibration.content_size = None
        snap = tick(p, 10.0, render("BAZA", 1600, 700))        # other aspect: no lock
        self.assertFalse(snap.size_adopted)
        self.assertIsNone(p.calibration.content_size)
        snap = tick(p, 11.0, render("BAZA", 1280, 720))        # same 16:9 aspect: lock
        self.assertTrue(snap.size_adopted)
        self.assertEqual(p.calibration.content_size, (1280, 720))
        self.assertIs(tick(p, 12.0, render("BAZA", 1600, 700)).status.state, EyeState.WRONG_SIZE)
        self.assertIs(tick(p, 13.0, render("BAZA")).status.state, EyeState.READY)

    def test_no_adoption_on_unknown_scene_or_unverified_crop(self):
        p = make_pipeline()
        p.calibration.content_size = None
        self.assertFalse(tick(p, 10.0, render("POPUP")).size_adopted)
        self.assertFalse(tick(p, 11.0, render("BAZA"), verified_crop=False).size_adopted)
        self.assertIsNone(p.calibration.content_size)

    def test_rois_disabled_when_crop_unverified(self):
        p = make_pipeline()
        snap = tick(p, 11.0, render("CZAT"), verified_crop=False)
        self.assertIsNone(snap.text_change)
        self.assertIn("kadr", snap.text_note)

    def test_new_chat_message_requests_ocr_once_after_settling(self):
        p = make_pipeline()
        wanted = []
        t = 100.0
        for i in range(40):
            t += 0.6
            snap = tick(p, t, render("CZAT", timer=i, chat_lines=3 if i < 20 else 4))
            wanted.append(snap.ocr_wanted)
        self.assertEqual(sum(wanted), 1)
        self.assertGreaterEqual(wanted.index(True), 20)

    def test_clock_on_base_never_requests_ocr(self):
        p = make_pipeline()
        t = 0.0
        for i in range(40):
            t += 0.6
            self.assertFalse(tick(p, t, render("BAZA", timer=i)).ocr_wanted)

    def test_analysis_rate_limited(self):
        p = make_pipeline()
        self.assertTrue(tick(p, 10.0, render("BAZA"), sampled=10.0).analysed)
        self.assertFalse(tick(p, 10.2, render("BAZA"), sampled=10.2).analysed)
        self.assertTrue(tick(p, 10.6, render("BAZA"), sampled=10.6).analysed)

    def test_same_frame_not_reanalysed(self):
        p = make_pipeline()
        img = render("BAZA")
        self.assertTrue(tick(p, 10.0, img, sampled=10.0).analysed)
        self.assertFalse(tick(p, 11.0, img, sampled=10.0).analysed)

    def test_manual_ocr_crop_respects_scene_binding(self):
        p = make_pipeline()
        tick(p, 10.0, render("BAZA"))
        crop, why = p.text_crop_for_ocr(10.1)
        self.assertIsNone(crop)                 # TEXT ROI belongs to CZAT
        tick(p, 11.0, render("CZAT"))
        crop, why = p.text_crop_for_ocr(11.1)
        self.assertIsNotNone(crop, why)

    def test_reset_on_new_generation(self):
        p = make_pipeline()
        tick(p, 10.0, render("BAZA"))
        p.reset(2)
        snap = tick(p, 10.5, render("BAZA"), session=1)     # frame from old session
        self.assertIs(snap.status.state, EyeState.STALE)


if __name__ == "__main__":
    unittest.main()
