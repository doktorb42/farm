"""farm/daysum.py: the day in short, from the day state's counters and result lines."""
import unittest

from farm import daysum


class DaySumTest(unittest.TestCase):
    def test_lines(self):
        d = {"rallies": 5, "fury": 4, "bounty_plunders": 3, "bounty_assist": 5, "trucks_plunders": 4,
             "trucks_trade": 2, "failures": 2, "shields_used": 1,
             "results": [[1, "heal", "leczenie: wysłane na 0:52:29 | x"], [2, "heal", "leczenie: wysłane na 0:40:00"],
                         [3, "gather", "zbieranie: wysłano 2 (oddziały 1, 2, 3)"], [4, "gather", "zbieranie: wysłano 1 (oddziały 1)"],
                         [5, "freebies", "darmowe nagrody: VIP, paliwo, magazyn: drewno 1B"],
                         [6, "freebies", "darmowe nagrody: nic nowego"], [7, "techs", "datki na technologie: 4"],
                         [8, "chopper", "chopper #772 X:1 Y:2: koniec za 3 min 0 s; wysłany wolny oddział"]]}
        hist = [(0.0, {"Zent": 100e6, "Food": 50e6, "Wood": 60e6, "Electricity": 70e6}),
                (3600.0, {"Zent": 130e6, "Food": 40e6, "Wood": 60e6, "Electricity": 75e6})]
        text = "\n".join(daysum.lines(d, hist, 0, 86400))
        self.assertIn("Leczenie: wysłane 2×", text)
        self.assertIn("Zbieranie: wysłane oddziały 3", text)
        self.assertIn("Darmowe nagrody: VIP, paliwo, magazyn", text)
        self.assertIn("Chopper: znalezione 1, z wysłanym oddziałem 1", text)
        self.assertIn("Bounty: plądrowanie 3/5, pomoc 5/5", text)
        self.assertIn("Zent +30.0M", text)
        self.assertIn("jedzenie −10.0M", text)
        self.assertIn("Tarcza 8h użyta: 1×", text)
        self.assertIn("Nieudane kroki (zrzuty w diagnostics): 2", text)
        self.assertIn("leczenia 2", daysum.one_line(d))

    def test_empty_day(self):
        self.assertTrue(daysum.lines({}))


    def test_problems_from_log(self):
        """15.12: the causes of the failed steps, from the activity log, most frequent first."""
        import tempfile
        import time
        from pathlib import Path
        day = "2026-12-15"
        log = "\n".join([
            "03:11:30  WYNIK: bounty: help 5 | bounty S sent; I don't know how to get back to the base; x",
            "05:06:18  WYNIK: bounty: help 0 | I don't know how to get back to the base | saved: diagnostics/a.png",
            "05:07:00  WYNIK: alliance gifts: collected 0 | Common: no “Claim All”",
            "05:08:00  eyes: MAP | bot: on | I don't know how to get back to the base",
            "06:13:00  WYNIK: trucks | My Truck: 3/4 but I don't see a free “+”",
        ])
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, f"farm_activity_{day}.log").write_text(log, encoding="utf-8")
            start = time.mktime(time.strptime(f"{day} 03:00", "%Y-%m-%d %H:%M"))
            out = daysum.problems(start, start + 86400, Path(tmp))
        self.assertEqual(out[0], "2× I don't know how to get back to the base (03:11–05:06)")
        self.assertIn("1× My Truck: #/# but I don't see a free “+” (06:13)", out)
        self.assertEqual(len(out), 2)                 # "no Claim All" and the panel line are not failures


if __name__ == "__main__":
    unittest.main()
