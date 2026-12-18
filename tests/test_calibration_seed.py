import tempfile
import unittest
from pathlib import Path

try:
    from peva.ui import seed_calibration
except ImportError:                      # no tkinter (Linux CI)
    seed_calibration = None


@unittest.skipIf(seed_calibration is None, "tkinter missing")
class CalibrationSeed(unittest.TestCase):
    def test_copies_default_once(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "eye_calibration.json"
            (Path(d) / "eye_calibration.default.json").write_text('{"version": 2}', encoding="utf-8")
            self.assertTrue(seed_calibration(path))
            path.write_text('{"version": 2, "mine": 1}', encoding="utf-8")
            self.assertFalse(seed_calibration(path))          # never overwrites the own one
            self.assertIn("mine", path.read_text(encoding="utf-8"))

    def test_no_default_no_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "eye_calibration.json"
            self.assertFalse(seed_calibration(path))
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
