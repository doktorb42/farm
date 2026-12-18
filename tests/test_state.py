"""Fail-closed proofs for the Eyes state model."""
import unittest

from peva.eyes.state import EyeInputs, EyeState, LinkStatus, evaluate_eye_state

GOOD = dict(link=LinkStatus.OK, binding_verified=True, capture_running=True, capture_error="",
            window_minimized=False, frame_age=0.4, stale_after=3.0, calibration_ready=True,
            scene_label="BAZA")


def state(**kw):
    return evaluate_eye_state(EyeInputs(**{**GOOD, **kw}))


class EyeStateTests(unittest.TestCase):
    def test_ready_only_when_everything_is_good(self):
        st = state()
        self.assertIs(st.state, EyeState.READY)
        self.assertTrue(st.ready)

    def test_each_single_failure_blocks_ready(self):
        cases = {
            "link=SANDBOX_ERROR": (dict(link=LinkStatus.SANDBOX_ERROR), EyeState.SANDBOX_ERROR),
            "link=AMBIGUOUS": (dict(link=LinkStatus.AMBIGUOUS), EyeState.AMBIGUOUS),
            "link=NO_WINDOW": (dict(link=LinkStatus.NO_WINDOW), EyeState.NO_WINDOW),
            "link=LOST": (dict(link=LinkStatus.LOST), EyeState.NO_WINDOW),
            "binding not verified": (dict(binding_verified=False), EyeState.NO_WINDOW),
            "capture stopped": (dict(capture_running=False), EyeState.CAPTURE_FAILED),
            "capture error": (dict(capture_error="boom"), EyeState.CAPTURE_FAILED),
            "minimized": (dict(window_minimized=True), EyeState.MINIMIZED),
            "never a frame": (dict(frame_age=None), EyeState.STALE),
            "old frame": (dict(frame_age=3.01), EyeState.STALE),
            "future frame": (dict(frame_age=-0.5), EyeState.STALE),
            "wrong size": (dict(size_ok=False), EyeState.WRONG_SIZE),
            "no calibration": (dict(calibration_ready=False), EyeState.CALIBRATION_REQUIRED),
            "unknown scene": (dict(scene_label="NIEZNANY"), EyeState.UNRECOGNIZED),
            "not analysed yet": (dict(scene_label=None), EyeState.UNRECOGNIZED),
            "paused": (dict(link=LinkStatus.PAUSED), EyeState.PAUSED),
        }
        for name, (kw, expected) in cases.items():
            with self.subTest(name):
                st = state(**kw)
                self.assertIs(st.state, expected)
                self.assertFalse(st.ready)

    def test_pixel_analysis_never_allowed_without_fresh_verified_frame(self):
        for kw in (dict(link=LinkStatus.AMBIGUOUS), dict(binding_verified=False),
                   dict(window_minimized=True), dict(frame_age=10.0), dict(capture_error="x"),
                   dict(link=LinkStatus.SANDBOX_ERROR), dict(link=LinkStatus.PAUSED)):
            with self.subTest(kw=kw):
                self.assertFalse(state(**kw).analysis_allowed)

    def test_priority_wrong_account_risk_beats_everything(self):
        # Ambiguity must be reported even if a perfectly fresh frame exists.
        st = state(link=LinkStatus.AMBIGUOUS, frame_age=0.1, scene_label="BAZA")
        self.assertIs(st.state, EyeState.AMBIGUOUS)
        st = state(link=LinkStatus.SANDBOX_ERROR, window_minimized=True)
        self.assertIs(st.state, EyeState.SANDBOX_ERROR)

    def test_wrong_size_blocks_analysis_and_comes_after_stale(self):
        self.assertFalse(state(size_ok=False).analysis_allowed)
        self.assertIs(state(size_ok=False, frame_age=None).state, EyeState.STALE)

    def test_minimized_reported_before_stale(self):
        self.assertIs(state(window_minimized=True, frame_age=20).state, EyeState.MINIMIZED)


if __name__ == "__main__":
    unittest.main()
