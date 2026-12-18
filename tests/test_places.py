import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from farm.settings import Settings, parse_place, place_text
from peva.hands import bounty
from peva.hands.verify import Word


class ParseTest(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(parse_place("773 545 48 obóz przy rzece"),
                         dict(state=773, x=545, y=48, name="obóz przy rzece", on=True))
        self.assertEqual(parse_place("#773 X:545 Y:48")["x"], 545)
        self.assertEqual(parse_place("773:545:48")["y"], 48)
        self.assertIsNone(parse_place("773 545"))
        self.assertIsNone(parse_place("773 545 4800"))
        self.assertEqual(place_text(parse_place("773 545 48 a")), "#773 · X 545 · Y 48 · a")

    def test_settings_keep_them(self):
        root = Path(tempfile.mkdtemp())
        s = Settings(root)
        s.set_place(parse_place("773 545 48"))
        s.set_place(parse_place("775 1 2 x"))
        s.set_place(parse_place("773 545 48 again"))          # same spot: kept once
        s2 = Settings(root)
        self.assertEqual([(p["state"], p["name"]) for p in s2["bounty_places"]], [(775, "x"), (773, "again")])
        s2.remove_place(0)
        self.assertEqual(len(Settings(root)["bounty_places"]), 1)


class RunPlacesTest(unittest.TestCase):
    def bp(self, enemy):
        b = bounty.BountyPlunder.__new__(bounty.BountyPlunder)

        class R:
            log = []
        b.r = R()
        b.rules = {"svs_enemy_state": enemy}
        b.went = []
        b.goto = lambda st, x, y: b.went.append((st, x, y)) or True
        b._area = lambda st, left: 1
        return b

    def test_rules_sort_the_list(self):
        places = [parse_place("772 1 1"), parse_place("769 2 2"), parse_place("773 3 3"), parse_place("773 4 4")]
        b = self.bp(773)                                   # SvS against 773
        self.assertEqual(b.run_places(places, 5), 2)
        self.assertEqual(b.went, [(773, 3, 3), (773, 4, 4)])
        b = self.bp(None)                                  # no SvS: any state but 772
        b.run_places(places, 5)
        self.assertEqual(b.went, [(769, 2, 2), (773, 3, 3), (773, 4, 4)])
        b = self.bp(None)
        b.run_places(places, 1)                            # today's plunders used up
        self.assertEqual(len(b.went), 1)


class GotoTest(unittest.TestCase):
    def test_state_not_read_back_means_no_search(self):
        b = bounty.BountyPlunder.__new__(bounty.BountyPlunder)
        clicks, typed = [], []

        class V:
            log = []

            def type_into(self, img, spot, text):
                typed.append(text)
                return True

        class R:
            log = []
            failure = None
            v = V()

            def frame(self):
                return Image.new("RGB", (1280, 720))

            def _click(self, img, spot, expect=None, what=""):
                clicks.append(what)

        class Ev:
            def __init__(self, nums):
                self.nums = nums

            def _box(self, img, box, sc=2):
                return [Word(n, 560, 95, 20, 10) for n in self.nums]

        class G:
            def __init__(self, r):
                pass

            def to_map(self):
                return True

            def open_search(self):
                return True

        b.r = R()
        with mock.patch("peva.hands.routines.Gatherer", G), mock.patch.object(bounty.time, "sleep", lambda s: None):
            b.ev = Ev(["772", "545", "48"])                # the state field kept 772
            self.assertFalse(b.goto(773, 545, 48))
            self.assertEqual(typed, ["773", "545", "48"])
            self.assertFalse(any(c.startswith("szukaj") for c in clicks))
            b.ev = Ev(["773", "545", "48"])
            self.assertTrue(b.goto(773, 545, 48))
            self.assertTrue(clicks[-1].startswith("szukaj #773"))


if __name__ == "__main__":
    unittest.main()


class OwnBaseTest(unittest.TestCase):
    def test_buff_without_attack_is_ours(self):
        from peva.hands import shield
        sh = shield.Shield.__new__(shield.Shield)
        clicks = []

        class R:
            log = []
            failure = None

            def frame(self):
                return Image.new("RGB", (1280, 720))

            def _click(self, img, spot, expect=None, what=""):
                clicks.append(what)

        class Ev:
            def __init__(self, texts):
                self.texts = texts

            def _box(self, img, box, sc=2):
                return [Word(t, 600, 300 + 20 * i, 40, 12) for i, t in enumerate(self.texts)]

            def _panel_words(self, img):
                return [Word("Peace", 600, 200, 40, 12)]

        class G:
            def __init__(self, r):
                pass

            def to_map(self):
                return True

        sh.r = R()
        with mock.patch("peva.hands.routines.Gatherer", G), mock.patch("peva.hands.bounty.to_home_base", lambda r: None), \
                mock.patch.object(shield.time, "sleep", lambda s: None):
            sh.ev = Ev(["[772F]Farm", "Buff", "Details"])            # farm nick, not "PEva"
            self.assertIsNotNone(sh.buff_info())
            sh.ev = Ev(["[UA0]Other", "Buff", "Scout", "Attack"])    # someone else's base
            self.assertIsNone(sh.buff_info())


class ShieldFirstTest(unittest.TestCase):
    def test_hands_stop_but_let_go(self):
        import threading
        from farm.app import AbortableOS, Interrupted
        done = []

        class OS:
            def click(self):
                done.append("click")

            def release(self):
                done.append("release")

            def cursor(self):
                return (1, 2)
        flag = threading.Event()
        os_ = AbortableOS(OS(), flag)
        os_.click()
        flag.set()
        with self.assertRaises(Interrupted):
            os_.click()
        os_.release()                                    # a pressed button is always let go
        self.assertEqual(os_.cursor(), (1, 2))
        self.assertEqual(done, ["click", "release"])
        self.assertFalse(issubclass(Interrupted, Exception))   # no `except Exception` swallows it

    def test_attack_stops_the_running_task(self):
        import threading
        from types import SimpleNamespace
        from farm.app import FarmPanel

        class Attack:
            def __init__(self, on):
                self.on = on

            def alarm(self, now):
                return self.on
        notes = []
        p = SimpleNamespace(busy=True, current="bounty", abort=threading.Event(), attack=Attack(True),
                            settings={"shield_on_attack": True}, shield_paused=lambda: False,
                            note=notes.append, status="")
        FarmPanel.preempt_for_shield(p)
        self.assertTrue(p.abort.is_set())
        p.busy, p.current = False, None                  # the task stopped
        FarmPanel.preempt_for_shield(p)
        self.assertFalse(p.abort.is_set())               # cleared: the shield task may move
        p.busy, p.current = True, "shield"               # the shield itself is never stopped
        FarmPanel.preempt_for_shield(p)
        self.assertFalse(p.abort.is_set())
        p.current, p.attack = "gather", Attack(False)    # no attack: nothing stopped
        FarmPanel.preempt_for_shield(p)
        self.assertFalse(p.abort.is_set())


class DonateHoldTest(unittest.TestCase):
    def test_held_until_the_attempts_are_gone(self):
        from peva.hands import events as ev
        count = {"left": 7}
        drags, clicks = [], []

        class V:
            def drag(self, img, a, b, steps=12, hold=0.15):
                drags.append(hold)
                count["left"] = max(0, count["left"] - 4)      # ~4 donations per hold
                return True

        class R:
            log = []
            failure = None
            panel = (474, 806)
            v = V()

            def to_base(self):
                return True

            def _open_side(self, name, ok):
                return True

            def frame(self):
                return Image.new("RGB", (1280, 720))

            def _click(self, img, spot, expect=None, what=""):
                clicks.append(what)
                if what.startswith("Donate"):
                    count["left"] -= 1

            def back_to_chat(self):
                pass

            def _back_out(self, n):
                pass

        class S:
            def set(self, k, v):
                pass

        e = ev.Events.__new__(ev.Events)
        e.r, e.s = R(), S()
        words = [Word("Develop", 500, 60, 40, 10), Word("Techs", 500, 400, 40, 10)]
        with mock.patch.object(ev.Events, "_panel_words", lambda self, img: words), \
                mock.patch.object(ev, "tech_attempts_left", lambda w: count["left"]), \
                mock.patch.object(ev, "thumb_up", lambda img: (600, 300)), \
                mock.patch.object(ev, "zent_donate", lambda img: (700, 600) if count["left"] else None), \
                mock.patch.object(ev.time, "sleep", lambda s: None):
            n = e.donate_techs()
        self.assertEqual(count["left"], 0)
        self.assertEqual(len(drags), 2)                        # 7 -> 3 -> 0 by holding
        self.assertEqual(n, 7)
        self.assertFalse(any(c.startswith("Donate") for c in clicks))


class AttackIconsTest(unittest.TestCase):
    SHOT = "/mnt/user-data/uploads/6c1e2968-image.png"

    def test_swords_twice_is_an_attack(self):
        from peva.hands.shield import AttackWatch
        w = AttackWatch()
        w.add(10, 100, swords=True, siren=True)
        self.assertFalse(w.alarm(100))
        w.add(10, 105, swords=True, siren=True)
        self.assertTrue(w.alarm(105))
        own = AttackWatch()                      # the farm's own attack march: swords, no siren
        own.add(10, 100, swords=True)
        own.add(10, 105, swords=True)
        self.assertFalse(own.alarm(105))
        own.add(10, 110, swords=True, siren=True)
        own.add(10, 111, swords=True, siren=True)
        own.clear(112)                           # "no shield now": old signs forgotten
        self.assertFalse(own.alarm(112))
        w2 = AttackWatch()
        for t in range(0, 30, 5):
            w2.add(10, t, swords=False)              # the siren alone / nothing: no alarm
        self.assertFalse(w2.alarm(30))

    def test_icons_on_the_real_attack(self):
        import os
        if not os.path.exists(self.SHOT):
            self.skipTest("no screenshot here")
        from peva.hands.shield import attack_icons
        siren, swords = attack_icons(Image.open(self.SHOT).convert("RGB").resize((1280, 720)))
        self.assertLess(abs(swords[0] - 112), 4)
        self.assertLess(abs(siren[0] - 65), 4)
        _, none = attack_icons(Image.new("RGB", (1280, 720), (120, 110, 60)))
        self.assertIsNone(none)


class AttackFrameTest(unittest.TestCase):
    def test_red_frame_seen_over_a_window(self):
        import os
        from peva.hands.shield import FRAME_ON, AttackWatch, attack_frame
        for f in ("/mnt/user-data/uploads/43c93b1e-image.png", "/mnt/user-data/uploads/6c1e2968-image.png"):
            if os.path.exists(f):                          # Alliance window / the map, both under attack
                self.assertGreater(attack_frame(Image.open(f)), FRAME_ON)
        plain = Image.new("RGB", (1280, 720), (130, 120, 80))
        self.assertLess(attack_frame(plain), 1)
        w = AttackWatch()
        w.add(5, 0, frame=11)
        w.add(5, 5, frame=12)
        self.assertTrue(w.alarm(5))


class GameCopyTest(unittest.TestCase):
    def test_the_games_copied_text(self):
        p = parse_place("Empty Land [#:769 X:486 Y:421]")
        self.assertEqual((p["state"], p["x"], p["y"], p["name"]), (769, 486, 421, "Empty Land"))
        self.assertEqual(parse_place("[#:773 X:545 Y:48]")["name"], "")
        self.assertEqual(parse_place("773 545 48 obóz")["name"], "obóz")


@unittest.skipUnless(__import__("os").environ.get("DISPLAY") or __import__("os").name == "nt", "no display")
class SecondFarmTest(unittest.TestCase):
    def test_another_box_has_its_own_day(self):
        import json
        import farm.app as app
        import tests.test_farm as tf
        with tempfile.TemporaryDirectory() as d, mock.patch.object(app, "ROOT", Path(d)), \
                mock.patch.object(app, "PlayerWindow", tf.FakeEyes):
            (Path(d) / "farm_settings.json").write_text(json.dumps({"sandbox": "Farm2"}))
            p = app.FarmPanel(app.Config())
            try:
                self.assertEqual((p.box, p.tag), ("Farm2", "_Farm2"))
                self.assertEqual(p.state.path.name, "farm_state_Farm2.json")
            finally:
                p.root.destroy()
            (Path(d) / "farm_settings.json").write_text(json.dumps({"sandbox": ""}))
            p = app.FarmPanel(app.Config())
            try:
                self.assertEqual((p.box, p.tag), ("PEva", ""))
                self.assertEqual(p.state.path.name, "farm_state.json")
            finally:
                p.root.destroy()


class ShieldLiveTest(unittest.TestCase):
    def test_tinted_back_arrow_of_personal_intel(self):
        import os
        from peva.hands.verify import back_arrow_fixed
        f = "/mnt/user-data/uploads/farmLastZ/diagnostics/routine_20261209_173830.png"
        if not os.path.exists(f):
            self.skipTest("no screenshot here")
        x, y = back_arrow_fixed(Image.open(f))
        self.assertLess(abs(x - 502), 4)
        self.assertLess(abs(y - 684), 4)
        self.assertIsNone(back_arrow_fixed(Image.new("RGB", (1280, 720), (90, 60, 40))))

    def test_insist_waits_out_a_moving_mouse(self):
        from peva.hands.verify import Verifier

        class OS:
            def __init__(self):
                self.pos = (0, 0)
                self.jolts = 3                # the operator moves it 3 times, then lets go
                self.clicks = 0

            def foreground(self):
                return 7

            def move(self, x, y):
                self.pos = (x, y)

            def cursor(self):
                if self.jolts:
                    self.jolts -= 1
                    self.pos = (self.pos[0] + 50, self.pos[1])
                return self.pos

            def click(self):
                self.clicks += 1

        os_ = OS()
        v = Verifier(os_, None, None, None, None)
        with mock.patch("peva.hands.verify.time.sleep", lambda s: None):
            self.assertFalse(v._click(7, (100, 100)))      # an ordinary task: gives way
            os_.jolts = 3
            v.insist = True
            self.assertTrue(v._click(7, (100, 100)))       # the shield: waits, then clicks
        self.assertEqual(os_.clicks, 1)
