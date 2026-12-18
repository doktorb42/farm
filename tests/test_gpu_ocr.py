import unittest
from pathlib import Path

from PIL import Image

from farm import gpu_ocr


def installed() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return True
    except ImportError:
        return False


class HybridTest(unittest.TestCase):
    def test_windows_first(self):
        calls = []
        ocr = gpu_ocr.hybrid(lambda img: ["win"])
        self.assertEqual(ocr(None), ["win"])
        self.assertEqual(calls, [])

    def test_off_gives_windows_empty(self):
        gpu_ocr.ENABLED["on"] = False
        try:
            self.assertEqual(gpu_ocr.hybrid(lambda img: [])(Image.new("RGB", (20, 20))), [])
        finally:
            gpu_ocr.ENABLED["on"] = True


@unittest.skipUnless(installed(), "rapidocr_onnxruntime not installed")
class ReadTest(unittest.TestCase):
    def test_hospital_panel(self):
        img = Image.open(Path(__file__).parent / "data" / "hospital_panel.png")
        texts = [w.text for w in gpu_ocr.words(img)]
        self.assertIn("48", texts)
        self.assertIn("01:01:27", texts)
        heal = next(w for w in gpu_ocr.words(img) if w.text == "01:01:27")
        self.assertTrue(200 < heal.cx < 320 and 420 < heal.cy < 460)    # the Heal button, panel pixels


if __name__ == "__main__":
    unittest.main()
