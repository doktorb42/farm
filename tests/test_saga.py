"""farm/saga.py: when squad 1 attacks a Saga zombie and how a fight is judged (15.12)."""
import tempfile
import time
import unittest
from pathlib import Path

from farm import saga


class SagaTest(unittest.TestCase):
    def test_reads(self):
        self.assertEqual(saga.kills("3/15"), (3, 15))
        self.assertIsNone(saga.kills("Like 3 different Posts"))
        self.assertEqual(saga.amount("24.9M"), 24.9e6)

    def test_decide(self):
        self.assertTrue(saga.decide(24.9e6, 14.7e6)[0])
        self.assertTrue(saga.decide(24.9e6, 30e6)[0])            # stronger: still tried (research)
        self.assertFalse(saga.decide(24.9e6, 40e6)[0])           # over 1.5x: no
        self.assertTrue(saga.decide(None, 14.7e6)[0])            # "Outcome uncertain": tried (15.12)

    def test_report_after(self):
        rows = ("czas_bitwy;strona;wynik;rodzaj;przeciwnik\n"
                "2026-12-15 20:01:42;atak;wygrana;druzynowa;(nie gracz)\n"
                "2026-12-15 20:10:00;atak;przegrana;druzynowa;(nie gracz)\n"
                "2026-12-15 20:05:00;obrona;przegrana;baza;OG doktorb\n")
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bitwy.csv"
            p.write_text(rows, encoding="utf-8")
            at = lambda s: time.mktime(time.strptime(s, "%Y-%m-%d %H:%M:%S"))   # noqa: E731
            self.assertEqual(saga.report_after(at("2026-12-15 20:01:00"), p), "wygrana")
            self.assertEqual(saga.report_after(at("2026-12-15 20:03:00"), p), "przegrana")
            self.assertIsNone(saga.report_after(at("2026-12-15 21:00:00"), p))


if __name__ == "__main__":
    unittest.main()


class Squad1Test(unittest.TestCase):
    def test_wants_squad1(self):
        self.assertTrue(saga.wants_squad1({"saga_open": True}))
        self.assertFalse(saga.wants_squad1({"saga_open": True, "saga_stop": "przegrana"}))
        self.assertFalse(saga.wants_squad1({}))


class FramedTest(unittest.TestCase):
    def test_framed_squad_shift(self):
        """OCR's "March" 8 px above the button: squad 1 still found (15.12 20:18)."""
        calls = []

        def fake(img, m, offs):
            calls.append(offs[1][1])
            return 1 if offs[1][1] == -121 else None
        n, offs = saga.framed_squad(None, None, fake)
        self.assertEqual((n, offs[1]), (1, (164, -121)))


class SkullMissTest(unittest.TestCase):
    """15.12 20:27: one look without the skull must not end the Saga seen at 20:23."""

    def run_miss(self, day):
        from unittest import mock
        from farm import saga

        class R:
            failure = None
            def to_base(self): return True
            def frame(self): return object()
        with mock.patch.object(saga.Saga, "_counter", return_value=None), \
                mock.patch.object(saga.time, "sleep"):
            return saga.Saga(R(), day).run(), day

    def test_seen_today_keeps_squad1(self):
        line, d = self.run_miss({"saga_open": True, "saga_top": 15, "saga_done": 4})
        self.assertIn("spróbuję za chwilę", line)
        self.assertTrue(d["saga_open"])

    def test_third_miss_means_off(self):
        d = {"saga_open": True, "saga_top": 15, "saga_done": 15}
        for _ in range(2):
            line, d = self.run_miss(d)
            self.assertIn("spróbuję za chwilę", line)
        line, d = self.run_miss(d)
        self.assertIn("wydarzenia teraz nie ma", line)
        self.assertFalse(d["saga_open"])

    def test_never_seen_means_off(self):
        line, d = self.run_miss({})
        self.assertIn("wydarzenia teraz nie ma", line)
        self.assertFalse(d["saga_open"])


class SagaRowTest(unittest.TestCase):
    def rows(self, d, on=True):
        from farm import plan
        return {r.label: r for r in plan.rows(d, {}, 1, saga_on=on)}

    def test_row_always_there(self):
        from farm import plan
        self.assertEqual(self.rows({})["Survival Saga (oddział 1)"].mark, plan.TODO)
        self.assertEqual(self.rows({}, on=False)["Survival Saga (oddział 1)"].mark, plan.OFF)
        r = self.rows({"saga_top": 15, "saga_done": 4, "saga_at": 1797362588.0, "saga_line": "atak 4/15"})
        self.assertEqual((r["Survival Saga (oddział 1)"].mark, r["Survival Saga (oddział 1)"].counter),
                         (plan.AGAIN, "4/15"))


class SagaProgressTest(unittest.TestCase):
    def test_open_saga_not_done(self):
        from farm import plan
        d = {"saga_top": 15, "saga_done": 6, "saga_at": 1797362588.0, "saga_line": "atak 7/15"}
        done, total = plan.progress(d, {}, 1)
        d2 = dict(d, saga_done=15, saga_complete=True)
        done2, total2 = plan.progress(d2, {}, 1)
        self.assertEqual((done2 - done, total2 - total), (1, 0))


class PowersTest(unittest.TestCase):
    def test_recommended(self):
        from farm.saga import recommended
        self.assertEqual(recommended("Recommended Power: 22,900,000 Team Up 16"), 22.9e6)
        self.assertIsNone(recommended("Team Up 16 Personal 8"))

    def test_decide_real(self):
        from farm.saga import decide
        self.assertTrue(decide(24.9e6, 22.9e6)[0])
        self.assertFalse(decide(10e6, 22.9e6)[0])


class CounterMaskTest(unittest.TestCase):
    def test_mask_keeps_only_letters(self):
        from pathlib import Path
        from PIL import Image
        from farm.saga import COUNTER, counter_mask
        img = Image.open(Path(__file__).parent / "data" / "saga_counter_10_15.png")
        # the strip is frame y 480..540 of 1280x720: the counter box lies inside it
        box = (0, COUNTER[1] * 720 - 480, COUNTER[2] * 1280, COUNTER[3] * 720 - 480)
        m = counter_mask(img.crop(tuple(int(v) for v in box))).convert("L")
        dark = sum(1 for v in m.getdata() if v < 128) / (m.width * m.height)
        self.assertTrue(0.02 < dark < 0.4, dark)     # letters only, no olive ground


class PopupSeenTest(unittest.TestCase):
    def test_sag_zombie(self):
        import re
        from peva.hands.verify import _norm
        seen = _norm("Lv.11-Sag Zombie Recommended Power: Team Up")
        self.assertTrue("saga" in seen or re.search(r"sag\w*\W*zombie", seen) or "recommended" in seen)


class SagaConfirmTest(unittest.TestCase):
    """Operator 15.12: not done until 15/15 is sure; errors never end the day."""

    def run_with(self, day, counter, report=None):
        from unittest import mock
        from farm import saga

        class R:
            failure = None
            def to_base(self): return True
            def frame(self):
                from PIL import Image
                return None if self.stop else Image.new("RGB", (1280, 720))
            def _click(self, *a, **k): self.stop = True
            stop = False
        with mock.patch.object(saga.Saga, "_counter", return_value=counter), \
                mock.patch.object(saga, "report_after", return_value=report), \
                mock.patch.object(saga.Saga, "_claim"), mock.patch.object(saga.time, "sleep"):
            return saga.Saga(R(), day).run(), day

    def test_full_needs_two_reads(self):
        line, d = self.run_with({"saga_kills": 15}, (15, 15))
        self.assertFalse(d.get("saga_complete"))
        line, d = self.run_with(d, (15, 15))
        self.assertTrue(d["saga_complete"])

    def test_full_and_mail_won(self):
        d = {"saga_kills": 14, "saga_pending": {"at": 0, "done": 14}}
        line, d = self.run_with(d, (15, 15), "wygrana")
        self.assertTrue(d["saga_complete"])

    def test_counter_stuck_is_no_loss(self):
        d = {"saga_kills": 11, "saga_pending": {"at": 0, "done": 11}}
        line, d = self.run_with(d, (11, 15), None)
        self.assertFalse(d.get("saga_stop"))
        self.assertFalse(d.get("saga_losses"))

    def test_mail_loss_pauses_then_stops(self):
        d = {"saga_kills": 12}
        for n in range(1, 4):
            d["saga_pending"] = {"at": 0, "done": 12}
            line, d = self.run_with(d, (12, 15), "przegrana")
        self.assertEqual(d["saga_losses"], 3)
        self.assertTrue(d["saga_stop"])


class SkullPinkTest(unittest.TestCase):
    def test_pink_at_15(self):
        from pathlib import Path
        from PIL import Image
        from farm.saga import skull_pink
        strip = Image.open(Path(__file__).parent / "data" / "saga_skull_pink.png")
        full = Image.new("RGB", (1280, 720), (150, 140, 80))
        full.paste(strip, (0, 440))
        self.assertTrue(skull_pink(full))
        grey = Image.open(Path(__file__).parent / "data" / "saga_counter_10_15.png")
        full2 = Image.new("RGB", (1280, 720), (150, 140, 80))
        full2.paste(grey, (0, 480))
        self.assertFalse(skull_pink(full2))


class ChestsTest(unittest.TestCase):
    def test_claims_until_cleared(self):
        from unittest import mock
        from PIL import Image
        from farm import saga

        class W:
            def __init__(self, t): self.text = t
        screens = iter([["Survival", "Saga", "Difficulty", "IX", "Defeat", "15/15"],
                        ["Congratulations!"], ["Survival", "Saga", "Defeat"],
                        ["Congratulations!"], ["Survival", "Saga", "Cleared", "this", "stage", "solo"]])

        class R:
            failure = None
            clicks = 0
            def frame(self): return Image.new("RGB", (1280, 720))
            def _click(self, *a, **k): R.clicks += 1
            def to_base(self): return True
        with mock.patch("peva.hands.routines.r_words", lambda r, img: [W(t) for t in next(screens)]), \
                mock.patch.object(saga.time, "sleep"):
            d = {}
            line = saga.Saga(R(), d)._chests(Image.new("RGB", (1280, 720)))
        self.assertTrue(d["saga_chests_done"] and d["saga_complete"])
        self.assertIn("2", line)


class GameTableTest(unittest.TestCase):
    def test_expected_power_matches_screen(self):
        from farm.saga import expected_power
        self.assertEqual(expected_power(0), 14.7e6)       # 15.12 first zombie
        self.assertEqual(expected_power(9), 23.3e6)       # seen 20:57
        self.assertEqual(expected_power(14), 24.7e6)
        self.assertIsNone(expected_power(15))
