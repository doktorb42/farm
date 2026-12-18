"""Tryb cienia (plan, sesja 3, W1) + wycinki z prawdziwych nieudanych kroków (9–12.12),
na których Windows OCR nie odczytał tego, czego krok szukał."""
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from farm import gpu_ocr, ocr_shadow
from peva.hands.verify import Word

DATA = Path(__file__).parent / "data"


def installed() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return True
    except ImportError:
        return False


class CompareTest(unittest.TestCase):
    def test_tokens_split_glued_text(self):
        self.assertEqual(ocr_shadow.tokens(["Owner#773[R4ZE]Chick-"]), ["owner", "773", "r4ze", "chick"])

    def test_glued_and_split_words_agree(self):
        d = ocr_shadow.compare(["Explore", "Treasure"], ["ExploreTreasure"])
        self.assertTrue(d["zgodne"])

    def test_only_rapid(self):
        # 11.12 03:12: Windows saw the cargo, not the owner line -> "owner is ?"
        d = ocr_shadow.compare(["Cargo", "Left", "100%"], ["Owner#773[R4ZE]Chick-", "Cargo Left", "100%"])
        self.assertEqual(d["tylko_rapid"], ["owner", "773", "r4ze", "chick"])
        self.assertEqual(d["tylko_win"], [])
        self.assertFalse(d["zgodne"])

    def test_misread_shows_both_ways(self):
        d = ocr_shadow.compare(["X:aoa", "Y:5111"], ["X:403 Y:511"])
        self.assertIn("aoa", d["tylko_win"])
        self.assertIn("5111", d["tylko_win"])
        self.assertIn("403", d["tylko_rapid"])


class ShadowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.rapid = [("Owner#773[R4ZE]Chick-", (0, 0, 50, 10))]

    def tearDown(self):
        self.tmp.cleanup()

    def shadow(self, **kw):
        return ocr_shadow.Shadow(self.dir, context=lambda: "trucks: plunder", lines=lambda img: self.rapid,
                                 start=False, **kw)

    def records(self):
        files = list(self.dir.glob("ocr_cien_*.jsonl"))
        return [json.loads(x) for f in files for x in f.read_text(encoding="utf-8").splitlines()]

    def test_decision_unchanged_windows_words_returned(self):
        s = self.shadow()
        win = [Word("Cargo", 1, 1, 10, 5)]
        got = s.wrap(lambda img: win)(Image.new("RGB", (1280, 720)))
        self.assertIs(got, win)                         # exactly what the bot got before
        self.assertEqual(s.q.qsize(), 1)                # the comparison waits for the background
        s.process(*s.q.get())
        rec = self.records()[0]
        self.assertEqual(rec["co"], "trucks: plunder")
        self.assertEqual(rec["obraz"], "klatka")
        self.assertIn("owner", rec["tylko_rapid"])
        self.assertIn("rapid", rec)                     # texts kept when they differ

    def test_windows_empty_reads_card_now_like_hybrid(self):
        s = self.shadow()
        got = s.wrap(lambda img: [])(Image.new("RGB", (200, 50)))
        self.assertEqual([w.text for w in got], ["Owner#773[R4ZE]Chick-"])
        rec = self.records()[0]
        self.assertTrue(rec["awaryjnie"])
        self.assertEqual(rec["obraz"], "wycinek")
        self.assertEqual(s.q.qsize(), 0)

    def test_card_off_returns_windows_empty(self):
        gpu_ocr.ENABLED["on"] = False
        try:
            s = self.shadow()
            self.assertEqual(s.wrap(lambda img: [])(Image.new("RGB", (20, 20))), [])
            self.assertEqual(self.records(), [])
        finally:
            gpu_ocr.ENABLED["on"] = True

    def test_switched_off_logs_nothing(self):
        s = self.shadow(enabled=lambda: False)
        s.wrap(lambda img: [Word("A", 0, 0, 1, 1)])(Image.new("RGB", (20, 20)))
        self.assertEqual(s.q.qsize(), 0)

    def test_full_queue_skips_not_blocks(self):
        s = self.shadow()
        read = s.wrap(lambda img: [Word("A", 0, 0, 1, 1)])
        for _ in range(ocr_shadow.MAX_QUEUE + 3):
            read(Image.new("RGB", (20, 20)))
        self.assertEqual(s.q.qsize(), ocr_shadow.MAX_QUEUE)
        self.assertEqual(s.stats["pominięte"], 3)

    def test_shield_time_reads_nothing_on_the_card(self):
        hold = {"on": True}
        s = self.shadow(hold=lambda: hold["on"])
        s.wrap(lambda img: [Word("A", 0, 0, 1, 1)])(Image.new("RGB", (20, 20)))
        self.assertEqual(s.q.qsize(), 0)                 # not even queued while the shield works

    def test_agreeing_reads_keep_no_text(self):
        self.rapid = [("Cargo Left", (0, 0, 1, 1))]
        s = self.shadow()
        s.process(Image.new("RGB", (20, 20)), ["Cargo", "Left"], 5, "x")
        rec = self.records()[0]
        self.assertTrue(rec["zgodne"])
        self.assertNotIn("rapid", rec)

    def test_summary(self):
        s = self.shadow()
        s.process(Image.new("RGB", (1280, 720)), ["Cargo"], 5, "trucks: plunder")
        self.rapid = [("Cargo", (0, 0, 1, 1))]
        s.process(Image.new("RGB", (200, 50)), ["Cargo"], 5, "healing")
        text = "\n".join(ocr_shadow.summary(next(self.dir.glob("*.jsonl"))))
        self.assertIn("odczytów: 2", text)
        self.assertIn("RapidOCR widział coś, czego Windows nie: 1 (50%)", text)
        self.assertIn("trucks: plunder", text)


@unittest.skipUnless(installed(), "rapidocr_onnxruntime not installed")
class RealFailuresTest(unittest.TestCase):
    """Wycinki z zrzutów nieudanych kroków; obok: co wtedy przeczytał Windows OCR."""

    def read(self, name, scale=1):
        img = Image.open(DATA / name)
        if scale > 1:
            img = img.resize((img.width * scale, img.height * scale), Image.Resampling.LANCZOS)
        return ocr_shadow.blob(t for t, _ in gpu_ocr.lines(img))

    def test_chat_card_coordinates(self):
        # 11.12 00:08 Windows: "X:aoa Y:5111" -- the card says X:403 Y:511
        text = self.read("shadow_chat_coords.png", scale=3)
        self.assertIn("403", text)
        self.assertIn("511", text)

    def test_truck_owner(self):
        # 11.12 03:12 Windows: no owner line -> "after Plunder! the owner is ?"
        text = self.read("shadow_truck_owner.png")
        self.assertIn("773", text)
        self.assertIn("r4ze", text)

    def test_march_window(self):
        # 11.12 04:01 Windows: one character
        text = self.read("shadow_march.png")
        self.assertIn("march", text)
        self.assertIn("000340", text)

    def test_chopper_popup_time_and_place(self):
        # 11.12 03:13 Windows: no time -> "chopper time not read"
        text = self.read("shadow_chopper_popup.png")
        self.assertIn("015702", text)
        self.assertIn("608", text)
        self.assertIn("516", text)


if __name__ == "__main__":
    unittest.main()


class BrokenSwitchTest(unittest.TestCase):
    """14.12: the switch raised (Settings has no .get) and every task died with it."""

    def test_switch_error_does_not_break_reading(self):
        import tempfile
        from farm.ocr_shadow import Shadow

        def broken():
            raise AttributeError("'Settings' object has no attribute 'get'")
        with tempfile.TemporaryDirectory() as d:
            sh = Shadow(Path(d), enabled=broken, start=False, lines=lambda im: [])
            word = type("W", (), {"text": "Gather"})()
            reader = sh.wrap(lambda image, *a, **k: [word])
            from PIL import Image
            self.assertEqual(reader(Image.new("RGB", (50, 20))), [word])
            self.assertGreaterEqual(sh.stats["błędy"], 1)

    def test_real_settings_switch_reads(self):
        import tempfile
        from farm.settings import Settings
        with tempfile.TemporaryDirectory() as d:
            s = Settings(Path(d))
            self.assertTrue(bool(s.d.get("ocr_shadow", True)))
        src = (Path(__file__).resolve().parents[1] / "farm" / "app.py").read_text(encoding="utf-8")
        self.assertNotIn("self.settings.get(", src)


class RapidFirstTest(unittest.TestCase):
    """W2 (14.12): the card reads first, Windows only when the card finds nothing."""

    def setUp(self):
        self._engine = gpu_ocr.engine
        gpu_ocr.engine = lambda: object()
        self.d = tempfile.TemporaryDirectory()
        self.win_calls = 0

    def tearDown(self):
        gpu_ocr.engine = self._engine
        self.d.cleanup()

    def _win(self, image, *a, **k):
        self.win_calls += 1
        return [Word("Claim", 0, 0, 10, 8)]

    def _shadow(self, found, log=False):
        return ocr_shadow.Shadow(Path(self.d.name), enabled=lambda: log, start=False, lines=lambda im: found)

    def test_card_first_and_glued_words_cut(self):
        sh = self._shadow([("Claimbonusreward", (0, 0, 160, 10))])
        got = sh.wrap(self._win, primary=lambda: "rapid")(Image.new("RGB", (200, 20)))
        self.assertEqual([w.text for w in got], ["Claim", "bonus", "reward"])
        self.assertEqual(self.win_calls, 0)            # no log: Windows is not asked at all

    def test_windows_when_card_reads_nothing(self):
        sh = self._shadow([])
        got = sh.wrap(self._win, primary=lambda: "rapid")(Image.new("RGB", (200, 20)))
        self.assertEqual([w.text for w in got], ["Claim"])

    def test_windows_setting_keeps_the_old_order(self):
        sh = self._shadow([("Other", (0, 0, 50, 10))])
        got = sh.wrap(self._win, primary=lambda: "windows")(Image.new("RGB", (200, 20)))
        self.assertEqual([w.text for w in got], ["Claim"])

    def test_no_card_engine_falls_back_to_windows(self):
        gpu_ocr.engine = lambda: None
        sh = self._shadow([("Other", (0, 0, 50, 10))])
        got = sh.wrap(self._win, primary=lambda: "rapid")(Image.new("RGB", (200, 20)))
        self.assertEqual([w.text for w in got], ["Claim"])

    def test_log_keeps_windows_beside(self):
        sh = self._shadow([("Gather", (0, 0, 50, 10))], log=True)
        got = sh.wrap(self._win, primary=lambda: "rapid")(Image.new("RGB", (200, 20)))
        self.assertEqual([w.text for w in got], ["Gather"])
        rec = json.loads(next(Path(self.d.name).glob("ocr_cien*.jsonl")).read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual(rec["glowny"], "rapid")
        self.assertEqual(self.win_calls, 1)


class SplitGluedTest(unittest.TestCase):
    def test_cuts_only_known_words(self):
        s = gpu_ocr.split_glued
        self.assertEqual(s("Dangerlurks"), ["Danger", "lurks"])
        self.assertEqual(s("missions,assistallies,plunder"), ["missions", "assist", "allies", "plunder"])
        self.assertEqual(s("torelocateyour"), ["to", "relocate", "your"])
        for keep in ("Farmland", "Lumberyard", "farmhixham", "[772F]MAXfarm1", "403.4M", "rewards.", "Treasure"):
            self.assertEqual(s(keep), [keep])
