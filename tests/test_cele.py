"""scan/cele.py: plunder targets for the operator, never NAP / own (operator 15.12)."""
import tempfile
import time
import unittest
from pathlib import Path

from scan import cele

ZWIAD = ("czas;gracz;sojusz;serwer;x;y;poziom_HQ;HP_HQ;max_HP_HQ;procent_do_zrabowania;"
         "zywnosc;drewno;elektrycznosc;zent;uid\n"
         "2026-12-15 10:00:00;Rich;ABCD;773;1;2;26;1;1;50;600000000;400000000;0;0;1\n"
         "2026-12-15 11:00:00;Friend;ROXY;772;3;4;27;1;1;50;900000000;900000000;0;0;2\n"
         "2026-12-15 12:00:00;Poor;EFGH;771;5;6;24;1;1;50;1000000;2000000;0;0;3\n"
         "2026-12-14 12:00:00;Rich;ABCD;773;1;2;26;1;1;50;1;1;0;0;1\n")


class CeleTest(unittest.TestCase):
    def test_order_and_nap(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "raporty").mkdir()
            (Path(tmp) / "raporty" / "zwiad.csv").write_text(ZWIAD, encoding="utf-8")
            now = time.mktime(time.strptime("2026-12-15 13:00:00", "%Y-%m-%d %H:%M:%S"))
            rows = cele.targets(Path(tmp), nap={"roxy"}, own=set(), now=now)
        self.assertEqual([r["gracz"] for r in rows], ["Friend", "Rich", "Poor"])
        self.assertEqual(rows[1]["lup_jw"], 500_000_000)          # the latest scout, half of 1G
        self.assertIn("NAP", rows[0]["flagi"])
        text = cele.report(rows)
        self.assertNotIn("Friend", text)                          # never listed as a target
        self.assertIn("Pominięte (NAP / swoi): 1", text)
        self.assertLess(text.index("Rich"), text.index("Poor"))


if __name__ == "__main__":
    unittest.main()
