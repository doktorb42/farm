"""scan/live.py: the shield-expired mail handed over to the bot (operator 15.12)."""
import json
import tempfile
import unittest
from pathlib import Path


class ShieldSignalTest(unittest.TestCase):
    def test_newest_expiry_written_once(self):
        from scan.live import shield_signal
        mails = [{"title": "Peace Shield Deactivated", "time": 1_797_000_000_000},
                 {"title": "Scout Report", "time": 1_797_000_500_000},
                 {"title": "Peace Shield Deactivated", "time": 1_797_000_100_000}]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tarcza_z_poczty.json"
            self.assertEqual(shield_signal(mails, 5.0, path), 1_797_000_100.0)
            self.assertEqual(json.loads(path.read_text())["expired_at"], 1_797_000_100.0)
            shield_signal(mails[:1], 6.0, path)                    # an older one: not written over
            self.assertEqual(json.loads(path.read_text())["expired_at"], 1_797_000_100.0)
            self.assertIsNone(shield_signal(mails[1:2], 7.0, path))


if __name__ == "__main__":
    unittest.main()
