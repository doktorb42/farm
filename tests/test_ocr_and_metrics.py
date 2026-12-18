"""OCR scheduling (regression for the stuck in-flight bug), OCR prep, metrics."""
import sys
import unittest
from unittest import mock

from PIL import Image

from peva.eyes.metrics import LatencyStats, ProcessMonitor, RateMeter
from peva.eyes.ocr import MAX_OCR_PIXELS, ocr_region, prepare_for_ocr
from peva.eyes.processing import OcrScheduler


class OcrSchedulerTests(unittest.TestCase):
    def test_rejected_result_releases_slot(self):
        """Stage 2 bug: a rejected OCR result left ocr_inflight=True forever."""
        s = OcrScheduler(min_interval=8)
        job = s.start(1, 100, now=0.0, kind="auto")
        self.assertFalse(s.can_start(1.0, "manual")[0])
        s.finish(job, accepted=False)
        self.assertTrue(s.can_start(1.0, "manual")[0])
        self.assertTrue(s.can_start(9.0, "auto")[0])
        self.assertEqual(s.rejected, 1)

    def test_auto_interval_but_manual_allowed(self):
        s = OcrScheduler(min_interval=8)
        s.finish(s.start(1, 1, 0.0, "auto"), True)
        self.assertFalse(s.can_start(3.0, "auto")[0])
        self.assertTrue(s.can_start(3.0, "manual")[0])

    def test_hung_worker_times_out(self):
        s = OcrScheduler(timeout=30)
        s.start(1, 1, 0.0, "manual")
        self.assertFalse(s.can_start(10.0, "manual")[0])
        self.assertTrue(s.can_start(31.0, "manual")[0])

    def test_stale_job_cannot_release_newer_job(self):
        s = OcrScheduler(timeout=5)
        old = s.start(1, 1, 0.0, "manual")
        s.can_start(6.0, "manual")              # times out old
        new = s.start(1, 1, 6.0, "manual")
        s.finish(old, False)
        self.assertIs(s.inflight, new)

    def test_auto_disabled_after_error_until_reset(self):
        s = OcrScheduler()
        s.auto_disabled_reason = "brak pakietu"
        self.assertFalse(s.can_start(100.0, "auto")[0])
        s.reset()
        self.assertTrue(s.can_start(100.0, "auto")[0])


class OcrPrepTests(unittest.TestCase):
    def test_small_text_upscaled(self):
        out = prepare_for_ocr(Image.new("RGB", (300, 40)))
        self.assertGreaterEqual(out.height, 120)

    def test_large_region_capped(self):
        out = prepare_for_ocr(Image.new("RGB", (1800, 1000)))
        self.assertLessEqual(out.width * out.height, MAX_OCR_PIXELS * 1.01)

    def test_missing_winocr_reports_error_not_crash(self):
        with mock.patch.dict(sys.modules, {"winocr": None}):
            out = ocr_region(Image.new("RGB", (100, 30)), "pl")
        self.assertEqual(out.text, "")
        self.assertIn("winocr", out.error)

    def test_missing_language_pack_message(self):
        fake = mock.Mock()
        fake.recognize_pil_sync.side_effect = AssertionError("Add-WindowsCapability ...")
        with mock.patch.dict(sys.modules, {"winocr": fake}):
            out = ocr_region(Image.new("RGB", (100, 30)), "pl")
        self.assertIn("pakietu OCR", out.error)

    def test_lines_extracted(self):
        fake = mock.Mock()
        fake.recognize_pil_sync.return_value = {"text": "a b", "lines": [{"text": "a"}, {"text": "b"}]}
        with mock.patch.dict(sys.modules, {"winocr": fake}):
            out = ocr_region(Image.new("RGB", (100, 30)), "en")
        self.assertEqual(out.lines, ("a", "b"))
        self.assertEqual(out.text, "a b")


class MetricsTests(unittest.TestCase):
    def test_rate(self):
        r = RateMeter(window=5)
        for i in range(11):
            r.tick(i * 0.5)
        self.assertAlmostEqual(r.rate(5.0), 2.0, places=1)
        self.assertEqual(r.rate(100.0), 0.0)

    def test_latency(self):
        lat = LatencyStats()
        self.assertEqual(lat.text(), "—")
        for v in range(1, 101):
            lat.add(v)
        self.assertEqual(lat.last, 100)
        self.assertAlmostEqual(lat.mean, 50.5)
        self.assertGreaterEqual(lat.p95, 94)

    def test_process_monitor_returns_numbers(self):
        m = ProcessMonitor()
        sum(i * i for i in range(200000))
        u = m.sample(min_interval=0.0)
        self.assertIsNotNone(u.cpu_percent_one_core)
        self.assertGreaterEqual(u.cpu_percent_one_core, 0)


if __name__ == "__main__":
    unittest.main()


class MultiLanguageOcrTests(unittest.TestCase):
    def fake(self, by_lang):
        engine = mock.Mock()
        engine.recognize_pil_sync.side_effect = lambda img, lang: {"text": by_lang.get(lang, ""), "lines": []}
        return engine

    def test_quality_heuristic(self):
        from peva.eyes.ocr import text_quality
        self.assertGreater(text_quality("Idk I think Max would disagree"), 0.6)
        self.assertGreater(text_quality("Привет как дела"), 0.6)
        self.assertLess(text_quality("1 |' ;l,. r~ 1l i ^ ,'"), 0.2)
        self.assertEqual(text_quality(""), 0.0)

    def test_good_main_read_never_retries(self):
        from peva.eyes.ocr import ocr_best
        eng = self.fake({"en": "hello there friend", "ru": "привет"})
        with mock.patch.dict(sys.modules, {"winocr": eng}):
            out = ocr_best(Image.new("RGB", (100, 30)), "en", ("ru",))
        self.assertEqual(out.text, "hello there friend")
        self.assertEqual(eng.recognize_pil_sync.call_count, 1)

    def test_broken_read_uses_better_pack(self):
        from peva.eyes.ocr import ocr_best
        eng = self.fake({"en": "1 |' ;l,. r~ 1l", "pl": "J!J! ^.", "ru": "Привет как дела"})
        with mock.patch.dict(sys.modules, {"winocr": eng}):
            out = ocr_best(Image.new("RGB", (100, 30)), "en", ("pl", "ru"))
        self.assertEqual(out.text, "Привет как дела")
        self.assertEqual(out.language, "ru")

    def test_bubble_output_marks_other_language(self):
        from peva.eyes.ocr import ocr_bubbles
        eng = self.fake({"en": "~|^ 1l", "ru": "Привет как дела"})
        img = Image.new("RGB", (100, 30))
        with mock.patch.dict(sys.modules, {"winocr": eng}):
            out = ocr_bubbles([("other", None, img)], "en", ("ru",))
        self.assertIn("{ru}", out.text)

    def test_available_languages_off_windows_is_empty(self):
        from peva.eyes.ocr import available_languages
        with mock.patch.dict(sys.modules, {"winrt.windows.media.ocr": None}):
            self.assertEqual(available_languages(), [])


class SameLanguageRegionTests(unittest.TestCase):
    def test_en_gb_is_not_a_fallback_for_en(self):
        from peva.eyes.ocr import ocr_best
        eng = mock.Mock()
        eng.recognize_pil_sync.side_effect = lambda img, lang: {"text": "~|^ 1l", "lines": []}
        with mock.patch.dict(sys.modules, {"winocr": eng}):
            ocr_best(Image.new("RGB", (100, 30)), "en", ("en-GB", "pl"))
        langs = [c.args[1] for c in eng.recognize_pil_sync.call_args_list]
        self.assertEqual(langs, ["en", "pl"])
