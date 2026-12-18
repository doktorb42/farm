import unittest

from peva.eyes.processing import OcrJob, accept_ocr_result, frame_is_usable


class FrameGuardTests(unittest.TestCase):
    def test_only_fresh_matching_session_accepted(self):
        args = dict(preview_session=3, generation=3, preview_time=10.0,
                    now=11.0, window_minimized=False, binding_verified=True)
        self.assertTrue(frame_is_usable(**args))
        for key, bad in (("preview_session", 4), ("generation", 4), ("now", 15),
                         ("window_minimized", True), ("binding_verified", False)):
            with self.subTest(key=key):
                self.assertFalse(frame_is_usable(**{**args, key: bad}))

    def test_future_frame_rejected(self):
        self.assertFalse(frame_is_usable(preview_session=1, generation=1,
                                         preview_time=20, now=10,
                                         window_minimized=False, binding_verified=True))

    def test_old_ocr_after_reconnect_or_changed_window_rejected(self):
        job = OcrJob(generation=8, hwnd=500, requested_at=10, kind="auto")
        kwargs = dict(generation=8, hwnd=500, active=True, binding_verified=True, now=12)
        self.assertTrue(accept_ocr_result(job, **kwargs))
        for key, bad in (("generation", 9), ("hwnd", 501), ("active", False),
                         ("binding_verified", False), ("now", 99)):
            with self.subTest(key=key):
                self.assertFalse(accept_ocr_result(job, **{**kwargs, key: bad}))


if __name__ == '__main__':
    unittest.main()
