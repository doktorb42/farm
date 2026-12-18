import time
import unittest
from unittest import mock

from PIL import Image, ImageDraw

from farm import heal


def hospital(handles):
    """A Hospital-like panel: grey rows, a blue framed handle with white bars per row."""
    im = Image.new("RGB", (1280, 720), (90, 110, 60))
    d = ImageDraw.Draw(im)
    d.rectangle((475, 200, 805, 650), fill=(222, 222, 222))
    for x, y in handles:
        d.rectangle((552, y - 4, 708, y + 4), fill=(70, 70, 70))
        d.rectangle((x - 8, y - 11, x + 8, y + 11), fill=(50, 90, 160))
        d.rectangle((x - 4, y - 8, x - 2, y + 8), fill=(250, 250, 250))
        d.rectangle((x + 2, y - 8, x + 4, y + 8), fill=(250, 250, 250))
    return im


class HandlesTest(unittest.TestCase):
    def test_found_top_to_bottom(self):
        got = heal.slider_handles(hospital([(700, 254), (559, 322), (617, 389)]))
        self.assertEqual(len(got), 3)
        self.assertLess(abs(got[0][0] - 700), 2)
        self.assertLess(abs(got[2][1] - 389), 2)

    def test_time(self):
        self.assertEqual(heal.parse_time("Heal 01:06:34"), 3994)
        self.assertEqual(heal.parse_time("09.04.00"), 32640)
        self.assertIsNone(heal.parse_time("Heal"))
        self.assertEqual(heal.fmt(3994), "1:06:34")


class FakeV:
    def __init__(self, panel):
        self.panel = panel
        self.drags = []

    def drag(self, img, a, b, steps=12, hold=0.15):
        self.drags.append((a, b))
        self.panel.move(a, b)
        return True

    def ocr_words(self, img):
        return []


class Panel:
    """Heal time proportional to how far the sliders are; Heal word on the blue button."""

    def __init__(self, xs):
        self.handles = [(x, 254 + 67.5 * i) for i, x in enumerate(xs)]
        self.clicked = []

    def move(self, a, b):
        self.handles = [((b[0] if abs(x - a[0]) < 3 and abs(y - a[1]) < 3 else x), y) for x, y in self.handles]

    def seconds(self):
        lo, hi = heal.SLIDER_X
        return int(sum((x - lo) / (hi - lo) for x, _ in self.handles) / len(self.handles) * 9 * 3600)


class HealerRunTest(unittest.TestCase):
    def test_slides_down_until_an_hour_then_heals(self):
        panel = Panel([700, 700, 700])

        class R:
            log = []
            failure = None

            def __init__(self):
                self.v = FakeV(panel)

            def frame(self):
                return hospital([(int(x), int(y)) for x, y in panel.handles])

            def to_base(self):
                return True

            def scene(self):
                return "MAPA"

            def _click(self, img, spot, expect=None, what=""):
                panel.clicked.append(what)
                return True

        h = heal.Healer(R())
        h.open = lambda: (h.r.frame(), [])
        h.heal_time = lambda img: panel.seconds()
        with mock.patch.object(heal.time, "sleep", lambda s: None):
            line = h.run()
        self.assertLessEqual(panel.seconds(), 3600)
        self.assertTrue(panel.clicked and panel.clicked[-1].startswith("Heal"))
        self.assertIn("leczenie", line)
        self.assertNotIn("Finish", " ".join(panel.clicked))


if __name__ == "__main__":
    unittest.main()


class NightFixesTest(unittest.TestCase):
    """09.12 02:28-02:32: the faults seen in the night run."""

    def test_swords_follow_the_truck(self):
        from peva.hands import trucks
        from peva.hands.verify import Word
        t = trucks.Trucks.__new__(trucks.Trucks)

        class Ev:
            def __init__(self, ws):
                self.ws = ws

            def _box(self, img, box, sc=2):
                return self.ws
        img = Image.new("RGB", (1280, 720))
        t.ev = Ev([Word("Plunder", 590, 425, 40, 12)])         # truck drove 35 px left
        self.assertEqual(t.swords(img), (610, 411))
        t.ev = Ev([Word("Details", 610, 270, 50, 14)])
        self.assertEqual(t.swords(img), (635, 414))
        t.ev = Ev([])
        self.assertIsNone(t.swords(img, retry=True))           # popup gone: no blind tap
        self.assertEqual(t.swords(img), (640, 0.577 * 720))

    def test_mines_melee_is_not_the_search_panel(self):
        from peva.hands.routines import NOT_SEARCH, has
        from peva.hands.events import EVENT_WORDS
        from peva.hands.verify import Word
        ws = [Word(t, 0, 0, 5, 5) for t in ("Gold", "Mine", "Advanced", "Mining", "Zone", "Detect", "Free", "Attempts")]
        self.assertTrue(has(ws, *NOT_SEARCH))
        self.assertTrue(has([Word("Mines", 0, 0, 5, 5), Word("Melee", 0, 0, 5, 5)], *EVENT_WORDS))


class TruckLimitTest(unittest.TestCase):
    def test_counter_read_mid_run(self):
        import farm.runner as fr

        class St:
            def __init__(self):
                self.d = {}

            def _day(self):
                return self.d

            def save(self):
                pass
        st = St()
        fr.mark_checked(st, "trucks", "trucki: splądrowane 1", ["plądrowanie: dziś 3/4", "plądrowanie: dziś już 4/4"])
        self.assertEqual(st.d["trucks_plunders"], 4)
        st = St()
        fr.mark_checked(st, "trucks", "trucki: splądrowane 0", ["plądrowanie: dziś 2/4"])
        self.assertEqual(st.d["trucks_plunders"], 2)


class VipExitTest(unittest.TestCase):
    def test_false_x_under_vip6_then_the_back_arrow(self):
        from peva.hands import routines as rt
        img = Image.new("RGB", (1280, 720))
        clicks = []

        class V:
            look_s = 2.0
            log = []

            def ocr_words(self, im):
                return []

        r = rt.Routines(V(), lambda: None if len(clicks) < 2 else "MAPA", lambda: img, (474, 806))
        r._look = lambda: (img, [])
        r._click = lambda im, spot, expect=None, what="": clicks.append(spot) or True
        with mock.patch.object(rt, "popup_close", lambda im: (638, 129)), \
                mock.patch.object(rt, "back_button", lambda im, p: (499, 687)), \
                mock.patch.object(rt, "search_panel_open", lambda im, w: False), \
                mock.patch.object(rt.time, "sleep", lambda s: None):
            self.assertTrue(r.to_base())
        self.assertEqual(clicks, [(638, 129), (499, 687)])     # the X once, then the back arrow


class RadarButtonTest(unittest.TestCase):
    def test_orange_claim_all_by_colour(self):
        img = Image.new("RGB", (1280, 720), (30, 50, 70))
        self.assertIsNone(heal.claim_all_button(img))
        ImageDraw.Draw(img).rectangle((572, 665, 703, 701), fill=(250, 180, 60))
        x, y = heal.claim_all_button(img)
        self.assertLess(abs(x - 637.5), 2)
        self.assertLess(abs(y - 683), 2)


class NurseIconTest(unittest.TestCase):
    def test_nurse_collects_then_hospital(self):
        from peva.hands.verify import Word
        seq = {"n": 0}
        clicks = []

        class V:
            def ocr_words(self, img):
                return [Word("Hospital", 600, 30, 60, 12)] if seq["n"] >= 2 else []

        class R:
            log = []
            failure = None
            v = V()

            def frame(self):
                return Image.new("RGB", (1280, 720))

            def to_base(self):
                return True

            def scene(self):
                return "MAPA"

            def _click(self, img, spot, expect=None, what=""):
                clicks.append(what)
                seq["n"] += 1

            def _dismiss_rewards(self):
                pass

        icons = {"hospital_icon.png": lambda: (68, 575) if seq["n"] >= 1 else None,
                 "helmet_icon.png": lambda: (68, 575) if seq["n"] == 0 else None,
                 "heal_help_icon.png": lambda: None}
        h = heal.Healer(R())
        with mock.patch.object(heal, "find_icon", lambda img, name, *a, **k: icons.get(name, lambda: None)()), \
                mock.patch.object(heal.time, "sleep", lambda s: None):
            got = h.open()
        self.assertIsNotNone(got)
        self.assertEqual(h.collected, 1)
        self.assertTrue(clicks[0].startswith("ikona pielęgniarki"))
        self.assertTrue(clicks[1].startswith("szpital"))


class Squad1ZzTest(unittest.TestCase):
    D = "/mnt/user-data/uploads/farmLastZ/diagnostics/"

    def test_first_face_zz(self):
        import os
        from peva.hands.events import Events
        from peva.hands.verify import Word
        if not os.path.exists(self.D + "routine_20261209_034748.png"):
            self.skipTest("no screenshots here")
        ev = Events.__new__(Events)
        ev._box = lambda img, box, sc=2: [Word("31s", 1240, 380, 20, 10)]
        self.assertTrue(ev.squad1_home(Image.open(self.D + "routine_20261209_034748.png")))   # zz
        self.assertFalse(ev.squad1_home(Image.open(self.D + "routine_20261209_030818.png")))  # 31s
        ev._box = lambda img, box, sc=2: [Word("0/4", 1240, 330, 20, 10)] if box[1] < 340 else []
        self.assertTrue(ev.squad1_home(Image.new("RGB", (1280, 720))))                      # nobody out


class EventsNoWaitTest(unittest.TestCase):
    def test_squad_out_leaves_at_once_and_comes_back_soon(self):
        import farm.runner as fr
        from peva.hands import events as ev

        class St:
            def rallies_left(self):
                return 2

            def fury_left(self):
                return 4

            def fury_now(self):
                return True

            def get(self, k):
                return {"rallies": 3, "fury": 0, "tasks_claimed": True}.get(k)

            def auto_due(self):
                return False

            def shop_left(self):
                return False

            def vip_left(self):
                return False

            def claim_again_due(self):
                return False

        class R:
            log = []

            def scene(self):
                return "MAPA"

            def frame(self):
                return Image.new("RGB", (1280, 720))

        st = St()
        e = ev.Events.__new__(ev.Events)
        e.r, e.s, e.wait_back, e.away, e.home, e.max_actions = R(), st, False, False, True, 6
        e.squad1_home = lambda img: False
        self.assertEqual(e.run(), 0)
        self.assertTrue(e.away)

        run = fr.Runner.__new__(fr.Runner)
        run.state, run.schedule = st, fr.Schedule()
        with mock.patch.object(ev.Events, "run", lambda self: 0):
            run._run("events", R())
        now = time.time()
        self.assertNotIn("events", run.schedule.due(now, {}, True))
        self.assertIn("events", run.schedule.due(now + fr.EVENTS_RECHECK_S + 1, {}, True))


class AfterFightsTest(unittest.TestCase):
    def test_squad1_gathers_right_after_the_last_fight(self):
        import farm.runner as fr
        from peva.hands import events as ev

        class St:
            def __init__(self):
                self.d = {}

            def _day(self):
                return self.d

            def save(self):
                pass

            def rallies_left(self):
                return 0

            def fury_left(self):
                return 0

            def fury_now(self):
                return True

            def get(self, k):
                return 5

        run = fr.Runner.__new__(fr.Runner)
        run.state, run.schedule = St(), fr.Schedule()
        run.settings = {"gather_squads": [1, 2, 3]}
        run.schedule.last["gather"] = time.time()
        with mock.patch.object(ev.Events, "run", lambda self: 1):
            run._run("events", None)
        self.assertIn("gather", run.schedule.due(time.time(), {}, False))
        self.assertTrue(run.state.d["squad1_gathers"])

    def test_duration_from_the_whole_screen(self):
        from peva.hands.verify import Word
        h = heal.Healer.__new__(heal.Healer)
        ws = [Word("ration:", 712, 587, 35, 9), Word("02:46:", 751, 587, 32, 9), Word("Heal", 734, 614, 23, 12)]
        self.assertEqual(h.page_duration(Image.new("RGB", (1280, 720)), ws), 2 * 3600 + 46 * 60 + 59)


class RememberedSlidersTest(unittest.TestCase):
    def test_already_under_an_hour_just_heal(self):
        panel = Panel([580, 559, 580])           # left so by the last heal: ~0.9 h

        class R:
            log = []
            failure = None

            def __init__(self):
                self.v = FakeV(panel)

            def frame(self):
                return hospital([(int(x), int(y)) for x, y in panel.handles])

            def to_base(self):
                return True

            def scene(self):
                return "MAPA"

            def _click(self, img, spot, expect=None, what=""):
                panel.clicked.append(what)

        h = heal.Healer(R())
        h.open = lambda: (h.r.frame(), [])
        h.heal_time = lambda img, words=None: panel.seconds()
        with mock.patch.object(heal.time, "sleep", lambda s: None):
            h.run()
        self.assertEqual(h.r.v.drags, [])                   # no sliding
        self.assertTrue(panel.clicked[-1].startswith("Heal"))
        self.assertEqual(panel.clicked, [panel.clicked[-1]])   # and no "Select all"


class AllianceHelpTest(unittest.TestCase):
    def test_handshake_icon_is_tapped_once(self):
        clicks = []

        class V:
            def ocr_words(self, img):
                return []

        class R:
            log = []
            failure = None
            v = V()

            def frame(self):
                return Image.new("RGB", (1280, 720))

            def to_base(self):
                return True

            def scene(self):
                return "MAPA"

            def _click(self, img, spot, expect=None, what=""):
                clicks.append(what)

        icons = {"heal_help_icon.png": lambda: (73, 583) if not clicks else None,
                 "hospital_icon.png": lambda: None, "helmet_icon.png": lambda: None}
        h = heal.Healer(R())
        with mock.patch.object(heal, "find_icon", lambda img, name, *a, **k: icons.get(name, lambda: None)()), \
                mock.patch.object(heal.time, "sleep", lambda s: None):
            self.assertIsNone(h.open())
        self.assertEqual(clicks, ["prośba o pomoc sojuszu (leczenie)"])
        self.assertEqual(h.helped, 1)


class ClaimAgainTest(unittest.TestCase):
    def test_rewards_looked_at_again_after_the_last_march(self):
        import tempfile
        from pathlib import Path
        from peva.hands import events as ev
        st = ev.EventState(Path(tempfile.mkdtemp()) / "s.json")
        st._day()
        st.set("rallies", 5)
        st.set("fury", 4)
        st.set("shop_done", True)
        st.set("vip_ok", True)
        st.set("vip_shop_ok", True)
        st.set("tasks_claimed", True)
        st.d["auto_at"] = time.time()
        st.set("claim_again_at", time.time() - 1)
        self.assertTrue(st.claim_again_due())
        st.set("claim_again_at", time.time() + 600)
        self.assertFalse(st.claim_again_due())


class SlideUpTest(unittest.TestCase):
    def test_a_short_heal_is_made_about_an_hour(self):
        panel = Panel([570, 559, 570])           # ~0.5 h: the hour half wasted

        class R:
            log = []
            failure = None

            def __init__(self):
                self.v = FakeV(panel)

            def frame(self):
                return hospital([(int(x), int(y)) for x, y in panel.handles])

            def to_base(self):
                return True

            def scene(self):
                return "MAPA"

            def _click(self, img, spot, expect=None, what=""):
                panel.clicked.append(what)

        h = heal.Healer(R())
        h.open = lambda: (h.r.frame(), [])
        h.heal_time = lambda img, words=None: panel.seconds()
        with mock.patch.object(heal.time, "sleep", lambda s: None):
            h.run()
        self.assertGreaterEqual(panel.seconds(), heal.MIN_HEAL_S)
        self.assertLessEqual(panel.seconds(), heal.MAX_HEAL_S)
        self.assertTrue(panel.clicked[-1].startswith("Heal"))

    def test_ratio_from_two_screens(self):
        self.assertAlmostEqual(3994 / 9984, heal.HEAL_RATIO, places=2)
        self.assertAlmostEqual(3687 / 9216, heal.HEAL_RATIO, places=2)
