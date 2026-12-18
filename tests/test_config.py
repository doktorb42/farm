import json
import tempfile
import unittest
from pathlib import Path
from peva.config import load_config


class ConfigTests(unittest.TestCase):
    def test_default_target(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)/"config.json"
            p.write_text('{}', encoding='utf-8')
            self.assertEqual(load_config(p).sandbox_name, 'PEva')

    def test_empty_target_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)/"config.json"
            p.write_text('{"sandbox_name": ""}', encoding='utf-8')
            with self.assertRaises(ValueError):
                load_config(p)


class Stage2AConfigTests(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "config.json"
            p.write_text(text, encoding="utf-8")
            return load_config(p)

    def test_old_config_still_loads_with_defaults(self):
        cfg = self.load(Path(__file__).resolve().parent.parent.joinpath("config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg.stale_after_ms, 3000)
        self.assertEqual(cfg.ocr_language, "en")

    def test_invalid_values_rejected(self):
        for bad in ('{"stale_after_ms": 100}', '{"stale_after_ms": 400, "minimum_capture_interval_ms": 250}',
                    '{"ocr_language": "pl; rm -rf"}', '{"ocr_language": ""}', '{"ocr_min_interval_ms": 10}',
                    '{"analysis_interval_ms": 50}', '{"unknown_key": 1}'):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    self.load(bad)

    def test_polish_ocr(self):
        self.assertEqual(self.load('{"ocr_language": "pl"}').ocr_language, "pl")


class FixedSizeConfigTests(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "config.json"
            p.write_text(text, encoding="utf-8")
            return load_config(p)

    def test_default_is_1280x720(self):
        self.assertEqual(self.load("{}").fixed_client_size, (1280, 720))

    def test_custom_and_disabled(self):
        self.assertEqual(self.load('{"fixed_client_size": [1600, 900]}').fixed_client_size, (1600, 900))
        self.assertIsNone(self.load('{"fixed_client_size": null}').fixed_client_size)

    def test_invalid_rejected(self):
        for bad in ('[100, 100]', '[1280]', '"1280x720"', '[1280.5, 720]', '[99999, 720]'):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    self.load('{"fixed_client_size": %s}' % bad)


class OcrFallbackConfigTests(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "config.json"
            p.write_text(text, encoding="utf-8")
            return load_config(p)

    def test_default_auto_and_custom(self):
        self.assertEqual(self.load("{}").ocr_fallback_languages, ("auto",))
        self.assertEqual(self.load('{"ocr_fallback_languages": ["pl", "tr"]}').ocr_fallback_languages, ("pl", "tr"))
        self.assertEqual(self.load('{"ocr_fallback_languages": []}').ocr_fallback_languages, ())

    def test_invalid(self):
        for bad in ('"pl"', '["pl; x"]', '[1]'):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    self.load('{"ocr_fallback_languages": %s}' % bad)


class ChannelLanguageConfigTests(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "config.json"
            p.write_text(text, encoding="utf-8")
            return load_config(p)

    def test_default_and_invalid(self):
        self.assertEqual(self.load("{}").ocr_channel_languages, {"Polski Chat": "pl"})
        self.assertEqual(self.load('{"ocr_channel_languages": {"World": "tr"}}').ocr_channel_languages, {"World": "tr"})
        for bad in ('["pl"]', '{"Polski Chat": "pl; x"}', '{"": "pl"}'):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    self.load('{"ocr_channel_languages": %s}' % bad)
