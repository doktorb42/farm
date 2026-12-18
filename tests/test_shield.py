import unittest

from PIL import Image

from peva.hands import shield as S
from peva.hands.verify import Word


def ws(*texts):
    return [Word(t, 100 + 10 * i, 400, 20, 10) for i, t in enumerate(texts)]


class ShieldTest(unittest.TestCase):
    def test_popup_8h_only(self):
        self.assertTrue(S.is_8h_shield(ws("Bh", "Peace", "Shield", "Protect", "for", "8", "hours", "Use")))
        self.assertFalse(S.is_8h_shield(ws("24h", "Peace", "Shield", "for", "24", "hours", "Use")))
        self.assertFalse(S.is_8h_shield(ws("Speedup", "Use")))

    def test_intel(self):
        self.assertEqual(S.intel_kind(ws("Personal", "Intel", "Attack", "from:")), "attack")
        self.assertEqual(S.intel_kind(ws("Personal", "Intel", "Scout", "from:")), "scout")
        self.assertIsNone(S.intel_kind(ws("Warehouse")))
        # 16.12 01:20: an event's zombie wave at the farm -- no shield
        self.assertEqual(S.intel_kind(ws("Personal", "Intel", "Farm", "D", "Marching...00:01:14",
                                         "Round", "1", "Regular", "Zo...")), "zombie")
        self.assertEqual(S.intel_kind(ws("Personal", "Intel", "Attack", "My", "Troops")), "troops")
        self.assertEqual(S.intel_kind(ws("Personal", "Intel", "MyTroops")), "troops")
        self.assertEqual(S.intel_kind(ws("Personal", "Intel", "Attack", "Headquarters")), "attack")
        self.assertEqual(S.intel_kind(ws("Personal", "Intel", "Attack", "My", "Troops", "Attack", "Headquarters")), "attack")

    def test_tint_both_edges(self):
        img = Image.new("RGB", (1280, 720), (120, 110, 70))
        self.assertLess(S.attack_tint(img), 15)
        red = Image.new("RGB", (1280, 720), (170, 100, 70))
        self.assertGreater(S.attack_tint(red), 25)
        half = Image.new("RGB", (1280, 720), (120, 110, 70))
        half.paste((200, 60, 60), (0, 0, 640, 720))                # only one side red: no
        self.assertLess(S.attack_tint(half), 25)

    def test_watch(self):
        w = S.AttackWatch()
        for t, v in ((0, 45), (5, 20), (10, 47)):
            w.add(v, t)
        self.assertFalse(w.alarm(10))
        w.add(44, 15)
        self.assertTrue(w.alarm(15))
        w.last_try = 15
        self.assertFalse(w.alarm(20))


if __name__ == "__main__":
    unittest.main()


class BarFractionTest(unittest.TestCase):
    def test_digits_on_the_bar(self):
        """12.12 07:00: the white "02:32:31" cut the bar -> "8 h 0 min" was read."""
        from pathlib import Path
        import numpy as np
        from PIL import Image
        from peva.hands.shield import bar_fraction
        a = np.asarray(Image.open(Path(__file__).parent / "data" / "shield_bar_0232.png").convert("RGB")).astype(int)
        hours = bar_fraction(a, 5) * 8
        self.assertAlmostEqual(hours, 2.54, delta=0.15)


class BusterdayDueTest(unittest.TestCase):
    """12.12 11:00:22 the Saturday shield ended while the bot waited for the mouse (it came
    back at 11:05:03): its end is as urgent as an attack."""

    def _app(self, until, weekday=5, tried=0.0, on=True, paused=False):
        import datetime
        from types import SimpleNamespace
        return SimpleNamespace(
            settings={"shield_busterday": on}, shield_paused=lambda: paused, buster_try=tried,
            _game_day=lambda: datetime.date(2026, 12, 12 + (weekday - 5)),
            state=SimpleNamespace(d={"shield_until": until}))

    def test_due(self):
        try:
            from farm.app import FarmApp
        except ImportError as exc:                     # no tkinter / the whole bot here
            self.skipTest(str(exc))
        now = 1_000_000.0
        due = lambda app: FarmApp.busterday_due(app, now)                 # noqa: E731
        self.assertTrue(due(self._app(now + 60)))                          # ends in a minute
        self.assertTrue(due(self._app(0)))                                 # end not known
        self.assertFalse(due(self._app(now + 3600)))                       # an hour left
        self.assertFalse(due(self._app(now + 60, weekday=4)))              # not Saturday
        self.assertFalse(due(self._app(now + 60, tried=now - 30)))         # tried 30 s ago
        self.assertFalse(due(self._app(now + 60, on=False)))
        self.assertFalse(due(self._app(now + 60, paused=True)))            # "main plunders"
