import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from farm import plan
from farm.runner import Schedule, gather_kinds, gather_squads, mark_checked
from farm.settings import Settings
from peva.hands.events import EventState, tech_attempts_left
from peva.hands.verify import Word


class SettingsTest(unittest.TestCase):
    def test_defaults_and_rules_file(self):
        with tempfile.TemporaryDirectory() as d:
            s = Settings(Path(d))
            self.assertEqual(s["gather_squads"], [1, 2, 3])
            self.assertTrue(s.task_on("bounty"))
            s.set_task("bounty", False)
            s.d.update(svs_enemy_state=773, svs_until=time.time() + 3600)
            s.save()
            s2 = Settings(Path(d))
            self.assertFalse(s2.task_on("bounty"))
            rules = json.loads((Path(d) / "peva_rules.json").read_text(encoding="utf-8"))
            self.assertEqual(rules["svs_enemy_state"], 773)
            self.assertNotIn("never_state", rules)          # 772 stays hard-coded, not a setting

    def test_bad_values_are_cleaned(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "farm_settings.json").write_text(json.dumps(
                {"gather_squads": [1, 5, 2, 2], "gather_kinds": ["Gold"], "nonsense": 1}), encoding="utf-8")
            s = Settings(Path(d))
            self.assertEqual(s["gather_squads"], [1, 2])
            self.assertEqual(s["gather_kinds"], ["Farmland"])
            self.assertNotIn("nonsense", s.d)


class PlanTest(unittest.TestCase):
    def day(self, **kw):
        d = {"rallies": 0, "fury": 0, "checked": {}}
        d.update(kw)
        return d

    def test_counters_and_marks(self):
        on = {k: True for k in plan.ORDER}
        d = self.day(rallies=5, fury=2, bounty_queue=6, bounty_assist=3, bounty_plunders=5,
                     trucks_plunders=4, trucks_trade=1, tech_left=0, fuel=1)
        rows = {r.label: r for r in plan.rows(d, on, weekday=1)}
        self.assertEqual(rows["Rajdy Boomer"].mark, plan.DONE)
        self.assertEqual(rows["Furylord"].counter, "2/4")
        self.assertEqual(rows["Furylord"].mark, plan.TODO)
        self.assertEqual(rows["Bounty: pomoc sojusznikom"].counter, "3/5")
        self.assertEqual(rows["Trucki: własne wysłane"].mark, plan.TODO)
        # donations refill over time: never "done", the counter says what is left
        self.assertEqual(rows["Datki na technologie (odnawiają się)"].mark, plan.TODO)
        self.assertEqual(rows["Datki na technologie (odnawiają się)"].counter, "zostało 0/20")
        self.assertEqual(rows["Bounty: misje w toku"].counter, "6/6")
        self.assertIn("paliwo 1/2", rows["Sklep VIP: darmowe + paliwo za Zent"].counter)

    def test_sunday_and_switched_off(self):
        on = {k: True for k in plan.ORDER}
        on["trucks"] = False
        rows = {r.label: r for r in plan.rows(self.day(), on, weekday=6)}
        self.assertEqual(rows["Furylord"].mark, plan.OFF)
        self.assertEqual(rows["Trucki: plądrowanie"].mark, plan.OFF)
        self.assertNotIn("trucks", plan.todo_tasks(self.day(), on, 6))

    def test_unknown_counter_is_todo(self):
        on = {k: True for k in plan.ORDER}
        rows = {r.label: r for r in plan.rows(self.day(), on, weekday=0)}
        self.assertEqual(rows["Trucki: plądrowanie"].counter, "?/4")
        self.assertEqual(rows["Trucki: plądrowanie"].mark, plan.TODO)
        self.assertEqual(plan.todo_tasks(self.day(), on, 0)[0], "events")


class ScheduleTest(unittest.TestCase):
    def test_everything_at_start_and_new_day(self):
        s = Schedule()
        on = {k: True for k in plan.ORDER}
        self.assertTrue(s.new_day("2026-12-09"))
        self.assertEqual(s.due(1000.0, on, True)[0], "events")
        for n in plan.ORDER:
            s.started(n, 1000.0)
        self.assertEqual(s.due(1001.0, on, True), [])
        self.assertEqual(s.due(1000.0 + 16 * 60, on, True), ["events"])
        self.assertEqual(s.due(1000.0 + 21 * 60, on, False), ["chopper"])  # the alliance chat, now and then
        self.assertEqual(s.due(1000.0 + 16 * 60, on, False), [])    # nothing left in the events today
        self.assertFalse(s.new_day("2026-12-09"))
        self.assertTrue(s.new_day("2026-12-10"))
        self.assertEqual(len(s.due(1001.0, on, False)), len(plan.ORDER) - 1)

    def test_restart_keeps_long_tasks(self):
        s = Schedule()
        on = {k: True for k in plan.ORDER}
        s.new_day("2026-12-10", {"bounty": {"at": 1000.0, "line": "x"}, "heal": {"at": 1000.0}})
        due = s.due(1300.0, on, False)
        self.assertNotIn("bounty", due)      # done 5 min before the restart: not again
        self.assertIn("heal", due)           # the quick ones: at once
        self.assertIn("bounty", s.due(1000.0 + 2 * 3600, on, False))
        self.assertTrue(s.new_day("2026-12-11", {"bounty": {"at": 99999.0}}))
        self.assertIn("bounty", s.due(1300.0, on, False))   # a new day: everything again

    def test_switched_off_never_due(self):
        s = Schedule()
        s.new_day(1)
        on = {k: True for k in plan.ORDER}
        on["mail"] = False
        self.assertNotIn("mail", s.due(0.0, on, True))


class GatherTest(unittest.TestCase):
    def settings(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            s = Settings(Path(d))
        s.save = lambda: None
        s.d.update(kw)
        return s

    def test_squad_one_waits_for_the_events(self):
        s = self.settings()
        self.assertEqual(gather_squads(s, events_pending=True), (2, 3))
        self.assertEqual(gather_squads(s, events_pending=False), (1, 2, 3))
        s.d["squad1_after_events"] = False
        self.assertEqual(gather_squads(s, events_pending=True), (1, 2, 3))

    def test_all_squads_out_while_the_main_plunders(self):
        """15.12: "Main łupi" -- every squad gathers (troops on the map do not die)."""
        import time
        s = self.settings()
        s.d["gather_squads"] = [2, 3]
        s.d["shield_pause_until"] = time.time() + 3600
        self.assertEqual(gather_squads(s, events_pending=True), (1, 2, 3))
        s.d["shield_pause_until"] = time.time() - 1
        self.assertEqual(gather_squads(s, events_pending=True), (2, 3))

    def test_kinds_take_turns(self):
        s = self.settings(gather_kinds=["Farmland", "Lumberyard"])
        self.assertEqual(gather_kinds(s, 0, 3), ["Farmland", "Lumberyard", "Farmland"])
        self.assertEqual(gather_kinds(s, 1, 2), ["Lumberyard", "Farmland"])


class HealPlanTest(unittest.TestCase):
    def test_heal_and_radar_rows(self):
        on = {k: True for k in plan.ORDER}
        d = {"checked": {"heal": {"at": time.time(), "line": "leczenie: wysłane na 0:58:10"}},
             "injured": 373, "radar_events": "0/38"}
        rows = {r.label: r for r in plan.rows(d, on, 2)}
        self.assertEqual(rows["Leczenie wojsk (po max 1 h)"].mark, plan.AGAIN)
        self.assertEqual(rows["Leczenie wojsk (po max 1 h)"].counter, "ranni 373")
        self.assertEqual(rows["Radar: Claim All"].counter, "zdarzenia 0/38")
        self.assertEqual(plan.TASKS["heal"][1], 3600)          # looked at every hour

    def test_rallies_from_the_game(self):
        from peva.hands.events import rallies_launched
        ws = [Word("Launch", 0, 0, 5, 5), Word("20", 0, 0, 5, 5), Word("13/20", 0, 0, 5, 5), Word("3/5", 0, 0, 5, 5)]
        self.assertEqual(rallies_launched(ws), 3)
        self.assertIsNone(rallies_launched([Word("13/20", 0, 0, 5, 5)]))


class BountyDoneTest(unittest.TestCase):
    def test_not_again_when_everything_is_done(self):
        d = {"bounty_done": True, "bounty_assist": 5, "bounty_plunders": 5}
        self.assertEqual(plan.finished_today(d), {"bounty"})
        self.assertEqual(plan.finished_today(dict(d, bounty_plunders=3)), set())   # plunder still open
        self.assertEqual(plan.finished_today(dict(d, bounty_plunders=3), plunder_live=False), {"bounty"})
        self.assertEqual(plan.finished_today({"bounty_assist": 5, "bounty_plunders": 5}), set())
        on = {k: True for k in plan.ORDER}
        rows = {r.label: r for r in plan.rows(d, on, 2)}
        self.assertEqual(rows["Bounty: misje"].mark, plan.DONE)
        s = Schedule()
        self.assertNotIn("bounty", s.due(time.time(), on, False, {"bounty"}))
        self.assertIn("bounty", s.due(time.time(), on, False))


class CountersTest(unittest.TestCase):
    def test_tech_attempts(self):
        ws = [Word("Attempts", 0, 0, 10, 8), Word("Left:", 0, 0, 10, 8), Word("Unlimited", 0, 0, 10, 8),
              Word("Attempts", 0, 0, 10, 8), Word("Left:", 0, 0, 10, 8), Word("4/20", 0, 0, 10, 8)]
        self.assertEqual(tech_attempts_left(ws), 4)
        self.assertIsNone(tech_attempts_left([Word("Unlimited", 0, 0, 10, 8)]))

    def test_truck_counters_from_the_game(self):
        with tempfile.TemporaryDirectory() as d:
            st = EventState(Path(d) / "s.json")
            mark_checked(st, "trucks", "trucki: splądrowane 2, wysłane własne 1",
                         ["trucki-plądrowanie: dziś już 3/4", "My Truck: dziś 2/4"])
            self.assertEqual(st.get("trucks_plunders"), 3)
            self.assertEqual(st.get("trucks_trade"), 2)
            self.assertIn("trucks", st.get("checked"))

    def test_gather_all_on_the_way_quiets_the_zz_hint(self):
        """14.12: the column showed "zz", the map said all squads out -- 13 rounds of 5 min."""
        with tempfile.TemporaryDirectory() as d:
            st = EventState(Path(d) / "s.json")
            mark_checked(st, "gather", "zbieranie: wysłane 0 (oddziały 1, 2, 3)",
                         ["oddziały 1, 2, 3 są w drodze"])
            self.assertTrue(st._day().get("gather_declined_at"))


try:
    import tkinter as tk
    HAVE_TK = True
except ImportError:  # pragma: no cover
    HAVE_TK = False


class FakeEyes:
    def __init__(self, *a, master=None, **kw):
        import tkinter as tk
        self.root = tk.Toplevel(master)
        self.last_snapshot = None
        self.link_message = "szukam okna"
        self.binding = None
        self.calibration = mock.Mock(chat_tabs=None)
        self.pipeline = mock.Mock(last_image=None, last_image_time=None)

    def show(self):
        pass

    def close(self):
        pass

    def frame_after(self, *a):
        return None


@unittest.skipUnless(HAVE_TK and (os.name == "nt" or os.environ.get("DISPLAY")), "Tk/display unavailable")
class PanelSmokeTest(unittest.TestCase):
    def test_panel_builds_and_ticks(self):
        import farm.app as app
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(app, "ROOT", Path(d)), mock.patch.object(app, "PlayerWindow", FakeEyes):
            p = app.FarmPanel(app.Config())
            p.root.update()
            p.tick()
            p.root.update()
            labels = [p.tree.item(i)["values"][1] for i in p.tree.get_children()]
            self.assertIn("Rajdy Boomer", labels)
            self.assertIn("Trucki: własne wysłane", labels)
            # "Main łupi": no shield for an hour, shown on the card
            p.main_plunders()
            self.assertTrue(p.shield_paused())
            p.update_view()
            self.assertIn("WSTRZYMANE", p.card_shield.detail.cget("text"))
            p.main_plunders()
            self.assertFalse(p.shield_paused())
            # a new game day: yesterday's report is written before the counters reset
            p.state.d.update(day="2026-12-01", rallies=5, fury=4)
            p.maybe_report()
            rep = Path(d) / "diagnostics" / "farm_dzien_2026-12-01.txt"
            self.assertTrue(rep.exists())
            self.assertIn("Rajdy Boomer", rep.read_text(encoding="utf-8"))
            self.assertEqual(p.state.d["rallies"], 0)
            # a recorded task in the list and in the plan
            p.settings.add_recorded("misje", "diagnostics/record_x", 24)
            p._refresh_recorded()
            self.assertEqual(p.rec_list.size(), 1)
            p.update_view()
            labels = [p.tree.item(i)["values"][1] for i in p.tree.get_children()]
            self.assertIn("Nagrane: misje", labels)
            p.toggle_bot()
            self.assertFalse(p.settings["bot_on"])
            p.update_view()
            self.assertIn("WYŁĄCZONY", p.switch.cget("text"))
            p.close()


if __name__ == "__main__":
    unittest.main()


class GoldDayTest(unittest.TestCase):
    def test_refresh_ticket_read_loosely(self):
        from peva.hands.bounty import refresh_cost
        for t, want in (("8/1", "ticket"), ("8/l", "ticket"), ("8|1", "ticket"), ("100", "diamond"), ("Refresh", "?")):
            self.assertEqual(refresh_cost([Word(t, 600, 690, 20, 10)], 720), want, t)

    def test_gold_days(self):
        from peva.hands.bounty import S_DAYS
        self.assertEqual(S_DAYS, (1, 5))          # Tuesday, Saturday: only S bounty missions are sent


class ZentPriceTest(unittest.TestCase):
    def test_price_read_loosely(self):
        from peva.hands.events import _ZENT_PRICE, merge_prices, price_text
        for t in ("24.0K", "@24.OK", "24,0 K", "24.0k", "1.2M"):
            self.assertTrue(_ZENT_PRICE.match(price_text(t)), t)
        for t in ("100", "120", "30"):                   # diamond prices are plain numbers: never Zent
            self.assertFalse(_ZENT_PRICE.match(price_text(t)), t)
        got = merge_prices([Word("24.0", 500, 600, 30, 12), Word("K", 532, 600, 8, 12), Word("100", 700, 600, 20, 12)])
        self.assertEqual([w.text for w in got], ["24.0K", "100"])


class CarouselTest(unittest.TestCase):
    """09.12: Lumberyard cut by the panel edge -> the bot clicked the empty space beyond it."""

    def test_selects_the_neighbour_never_the_empty_edge(self):
        from PIL import Image
        from peva.hands import routines as R
        img = Image.new("RGB", (1280, 720))
        clicks = []

        class FakeR:
            log = []
            failure = None

            def frame(self):
                return img

            def _click(self, im, spot, expect=None, what=""):
                clicks.append((spot, what))
                return True

            def _drag(self, *a, **k):
                clicks.append(("drag", a[-1] if a else ""))
                return True

        y = 507
        before = [Word("Zombie", 505, y, 46, 12), Word("Boomer", 600, y, 50, 12), Word("Farmland", 695, y, 60, 12),
                  Word("Lu", 776, y, 14, 12)]
        after = [Word("Boomer", 505, y, 50, 12), Word("Farmland", 600, y, 60, 12), Word("Lumberyard", 690, y, 74, 12)]
        reads = [before, after]
        g = R.Gatherer(FakeR())
        g._bottom_words = lambda im: reads.pop(0) if reads else after
        with mock.patch.object(R.time, "sleep", lambda s: None):
            self.assertTrue(g._pick_type("Lumberyard"))
        self.assertIn("Farmland", clicks[0][1])                      # first: select the visible neighbour
        self.assertLess(clicks[0][0][0], 0.62 * 1280)                # inside the panel
        self.assertEqual(clicks[1][1], "Lumberyard")
        self.assertLess(abs(clicks[1][0][0] - 727), 2)


class ZentCoinTest(unittest.TestCase):
    def test_coin_found_gem_not(self):
        from PIL import Image, ImageDraw
        from peva.hands.events import zent_coins
        coin = Image.open(Path(__file__).resolve().parents[1] / "peva" / "hands" / "templates" / "zent_coin.png")
        frame = Image.new("RGB", (1280, 720), (120, 90, 50))
        frame.paste(coin.convert("RGB"), (600, 500))
        d = ImageDraw.Draw(frame)
        d.polygon([(720, 500), (735, 515), (720, 530), (705, 515)], fill=(60, 140, 240))   # a blue "gem"
        frame.paste(coin.convert("RGB"), (600, 20))        # the resource bar at the top: not a price
        got = zent_coins(frame, 0.4)
        self.assertEqual(len(got), 1)
        self.assertLess(abs(got[0][0] - 614), 4)
        self.assertLess(abs(got[0][1] - 515), 4)


class FreebiesAfterStartTest(unittest.TestCase):
    """17.12: data (warehouse, fuel) read right after a start, unless fresh (< 30 min)."""

    def test_restart(self):
        import time
        from farm.runner import Schedule
        old = {"freebies": {"at": time.time() - 3600}, "trucks": {"at": time.time() - 3600}}
        s = Schedule()
        s.new_day("d", old)
        self.assertEqual(s.last["freebies"], float("-inf"))
        self.assertNotEqual(s.last["trucks"], float("-inf"))
        fresh = {"freebies": {"at": time.time() - 600}}
        s = Schedule()
        s.new_day("d", fresh)
        self.assertNotEqual(s.last["freebies"], float("-inf"))
