"""Doing the tasks: which one is due, running one with the hands, writing down
what the game's counters said (into the day state, for the day plan)."""
from __future__ import annotations

import re
import time
from pathlib import Path

from farm.plan import ORDER, TASKS, recorded_ok


class Schedule:
    """When each task was last started. At the start and at every new game day
    everything is due at once (like a person who logs in and does it all)."""

    def __init__(self) -> None:
        self.last = {n: float("-inf") for n in ORDER}
        self.day = None

    def new_day(self, day, checked=None) -> bool:
        if day == self.day:
            return False
        first = self.day is None
        self.day = day
        for n in self.last:
            self.last[n] = float("-inf")
        if first and checked:
            # a restart in the same game day (10.12 14:27/14:38/14:47: three restarts -> the
            # 4-minute bounty tour of 9 places three times in 20 min): the long tasks keep
            # the time they were last done today; the quick ones are looked at again at once
            for n in KEEP_ON_RESTART:
                c = checked.get(n)
                if isinstance(c, dict) and isinstance(c.get("at"), (int, float)):
                    # freebies read the warehouse, speed-ups and fuel for the panel: after a
                    # start they go at once unless done within the last 30 min (operator 17.12)
                    if n == "freebies" and time.time() - float(c["at"]) > FRESH_DATA_S:
                        continue
                    self.last[n] = float(c["at"])
        return True

    def due(self, now: float, tasks_on: dict, events_pending: bool, finished=()) -> list[str]:
        return [n for n in ORDER
                if tasks_on.get(n, True) and n not in finished
                and now - self.last.get(n, float("-inf")) >= TASKS[n][1]
                and (n != "events" or events_pending)]

    def started(self, name: str, now: float) -> None:
        self.last[name] = now


FRESH_DATA_S = 30 * 60        # warehouse/fuel data older than this: read again right after a start
KEEP_ON_RESTART = ("bounty", "trucks", "freebies", "train", "radar", "gifts", "mail", "techs")
HEAL_UNREAD_S = 5 * 60         # a heal running, its time unread: a look again after this long
EVENTS_RECHECK_S = 60          # fights left and squad 1 out: events again after this long
RECORDED_RETRY_S = 30 * 60      # a daily recorded task that failed: try again after this long


def recorded_due(recorded, checked: dict, last: dict, now: float) -> list[str]:
    """Recorded tasks due now. Daily ones (every_h >= 24): once per game day, until one
    run went through; the others every `every_h` hours."""
    out = []
    for rec in recorded:
        if not rec.get("on", True):
            continue
        task = "rec:" + rec["name"]
        every = float(rec.get("every_h", 24)) * 3600
        t = last.get(task, float("-inf"))
        if every >= 24 * 3600:
            c = checked.get(task)
            ok = bool(c) and recorded_ok(c.get("line", ""))
            if not ok and now - t >= RECORDED_RETRY_S:
                out.append(task)
        elif now - t >= every:
            out.append(task)
    return out


def gather_squads(settings, events_pending: bool, now: float | None = None) -> tuple:
    """Squad 1 leads the rallies and Furylord: it gathers once today's events are
    done (or always, if the operator switched that off). While the main plunders the
    farm ("Main łupi") every squad goes out: troops on the map do not die (operator 15.12:
    09.12 5775 dead, the hospital takes only the first hit)."""
    import time as _t
    if float(settings["shield_pause_until"] or 0) > (now or _t.time()):
        return (1, 2, 3)
    squads = [n for n in settings["gather_squads"] if n in (1, 2, 3)]
    if 1 in squads and settings["squad1_after_events"] and settings.task_on("events") and events_pending:
        squads.remove(1)
    return tuple(squads)


def gather_kinds(settings, turn: int, n: int = 3) -> list[str]:
    """The resources for the squads going out now, taking turns between visits."""
    kinds = list(settings["gather_kinds"]) or ["Farmland"]
    k = turn % len(kinds)
    kinds = kinds[k:] + kinds[:k]
    return [kinds[i % len(kinds)] for i in range(n)]


def mark_checked(state, name: str, line: str, log) -> None:
    """The day state's memory: when each task was checked, and the truck counters
    read from the game ("dziś już x/4"; never our own clicks)."""
    d = state._day()
    d.setdefault("checked", {})[name] = {"at": time.time(), "line": (line or "")[:140]}
    res = d.setdefault("results", [])           # the day's summary (farm/daysum.py)
    res.append([round(time.time()), name, (line or "")[:200]])
    del res[:-400]
    text = (line or "") + " " + " ".join(log or [])
    # 14.12 20:33-21:09: "zz" in the column, the map says all on the way -- every 5 min the same
    if name == "gather" and ("już coś zbiera" in text or "są w drodze" in text):
        d["gather_declined_at"] = time.time()         # the "zz" hint waits (app.watch_squads)
    if name == "trucks":
        m = re.findall(r"plądrowanie: dziś (?:już )?(\d)/4", text)
        got = re.search(r"splądrowane (\d)", text)
        if m:
            d["trucks_plunders"] = int(m[-1])
        elif got and int(got.group(1)):
            d["trucks_plunders"] = min(4, int(d.get("trucks_plunders") or 0) + int(got.group(1)))
        m = re.findall(r"(?:My Truck: dziś (?:już )?|\(dziś )(\d)/4", text)
        if m:
            d["trucks_trade"] = max(int(x) for x in m)
    state.save()


class Runner:
    def __init__(self, root: Path, state, settings, make_routines) -> None:
        self.root = Path(root)
        self.state = state                    # EventState (farm_state.json)
        self.settings = settings
        self.make_routines = make_routines    # () -> fresh Routines (the farm kind: ends on the base)
        self.schedule = None                  # the panel's Schedule (events: an early second look)
        self.gather_turn = 0

    def run(self, name: str, r) -> str:
        line = self._run(name, r)
        mark_checked(self.state, name, line, r.log)
        try:
            self.log_stocks(r)
        except Exception:  # noqa: BLE001 -- the diary must never break a task
            pass
        return line

    def stocks(self, r) -> dict:
        """The top bar's four stocks now ({} when unread); every read is also remembered."""
        from farm import resources
        if r.scene() not in ("BAZA", "MAPA"):
            r.to_base()
        img = r.frame()
        got = resources.read_bar(r, img) if img is not None and r.scene() in ("BAZA", "MAPA") else {}
        if got:
            self.last_stock = (got, time.time())
        return got

    def log_stocks(self, r) -> None:
        """The resources diary (diagnostics/zasoby.csv): once an hour, after a task."""
        from farm import resources
        now = time.time()
        if now - getattr(self, "stock_logged", 0.0) < resources.EVERY_S:
            return
        got, t = getattr(self, "last_stock", ({}, 0.0))
        if not got or now - t > 300:
            got = self.stocks(r)
        if got:
            # held back (a big jump): read again in 10 min -- two equal reads are believed
            ok = resources.append(got)
            if not ok:
                # held back (a big jump, 17.12: electricity 88.8M -> 48.1M on healing): a new
                # frame read again at once -- two equal reads are believed
                time.sleep(1.0)
                again = self.stocks(r)
                ok = bool(again) and resources.append(again)
            self.stock_logged = now if ok else now - resources.EVERY_S + 600

    def reserve_block(self, r, what: str) -> str | None:
        """Training / healing eat resources: below the reserve (for the main) they wait."""
        from farm import resources
        from peva.hands.routines import fmt_stock
        try:
            reserve = float(self.settings["spend_reserve_m"] or 0) * 1e6
        except (KeyError, TypeError, ValueError):
            reserve = 0.0
        if reserve <= 0:
            return None
        low = resources.below_reserve(self.stocks(r), reserve)
        if not low:
            return None
        return (f"{what}: wstrzymane — zapas poniżej {fmt_stock(reserve)}: "
                + ", ".join(f"{resources.PL[k]} {fmt_stock(self.last_stock[0][k])}" for k in low))

    def _run(self, name: str, r) -> str:
        from peva.hands.events import Events
        st = self.state
        if name.startswith("rec:"):
            from farm.replay import Replayer
            rec = next((x for x in self.settings["recorded"] if "rec:" + x["name"] == name), None)
            if rec is None:
                return f"{name[4:]}: nie ma takiego nagrania w ustawieniach"
            folder = Path(rec["dir"])
            if not folder.is_absolute():
                folder = self.root / folder
            rp = Replayer(r, folder, rec["name"])
            done = rp.run()
            return f"nagrane „{rec['name']}”: kroków {done}/{len(rp.steps)}"
        if name == "gather":
            from peva.hands.routines import Gatherer
            g = Gatherer(r)
            # squad 1 waits only for today's rallies and Furylord (not for the shop / VIP / Auto Team-Up)
            fights_left = bool(st.rallies_left() or st.fury_left())
            fights_left = fights_left if self.settings.task_on("events") else False
            if self.settings["saga_on"]:
                from farm.saga import wants_squad1      # 15.12: the Saga zombies need squad 1 home
                fights_left = fights_left or wants_squad1(st._day())
            if self.settings["hunt_on"]:
                from farm import hunt                   # 17.12: Snow Leopards need squad 1 home
                fights_left = fights_left or hunt.wants_squad1(st._day())
            g.squads = gather_squads(self.settings, fights_left)
            if not g.squads:
                return "zbieranie: żaden oddział nie jest ustawiony do zbierania"
            kinds = gather_kinds(self.settings, self.gather_turn, len(g.squads))
            g.smart = bool(self.settings["gather_smart"])
            self.gather_turn += 1
            return f"zbieranie: wysłano {g.run(kinds)} (oddziały {', '.join(map(str, g.squads))})"
        if name == "events":
            # no standing and waiting for squad 1: march, other tasks meanwhile, and a look
            # again a minute later -- "zz" on its face = the next Furylord / rally (operator 09.12)
            ev = Events(r, st, max_actions=6, wait_back=False)
            st_ = getattr(self, "settings", None)          # one place for the shop + VIP
            ev.shop_and_vip = not (hasattr(st_, "task_on") and st_.task_on("freebies"))
            got = ev.run()
            if (st.rallies_left() or (st.fury_left() and st.fury_now())) and self.schedule is not None:
                self.schedule.last["events"] = time.time() - TASKS["events"][1] + EVENTS_RECHECK_S
            if not (st.rallies_left() or st.fury_left()) and not st._day().get("squad1_gathers") \
                    and 1 in self.settings["gather_squads"] and self.schedule is not None:
                d = st._day()
                # today's rallies and Furylords done: squad 1 goes gathering now, not in 30 min
                d["squad1_gathers"] = True
                st.save()
                self.schedule.last["gather"] = float("-inf")
            return (f"wydarzenia: marszów {got} (dziś: rajdy {st.get('rallies')}/5, "
                    f"Furylord {st.get('fury')}/4)")
        if name == "techs":
            return f"datki na technologie: {Events(r, st).donate_techs()}"
        if name == "bounty":
            from peva.hands import bounty
            line = bounty.run(r, Events(r, st))
            r2 = self.make_routines()
            line += " | " + bounty.plunder_run(r2, Events(r2, st), self.root,
                                                 self.settings["bounty_places"])
            r.log += r2.log
            r.failure = r.failure or r2.failure
            return line
        if name == "trucks":
            from peva.hands import trucks
            left = 4 - int(st._day().get("trucks_plunders") or 0)      # the game's count, read earlier today
            return trucks.run(r, Events(r, st), self.root, plunder_limit=max(0, left))
        if name == "chopper":
            from farm.chopper import Chopper
            try:
                join_on = bool(self.settings["chopper_join"])
            except (KeyError, TypeError):
                join_on = False
            return Chopper(r, st, fights_left=bool(st.rallies_left() or st.fury_left()), join_on=join_on).scan()
        if name == "heal":
            stop = self.reserve_block(r, "leczenie")
            if stop:
                return stop
            from farm.heal import Healer
            h = Healer(r, st)
            line = h.run()
            if h.left is not None and self.schedule is not None:
                # the next look when this heal ends (+1 min), not an hour later (09.12: ended
                # 23:57, the next check would have been 00:42); time unread -> in 5 min
                wait = HEAL_UNREAD_S if h.left < 0 else min(TASKS["heal"][1], h.left + 60)
                self.schedule.last["heal"] = time.time() - TASKS["heal"][1] + max(120, wait)
            if h.injured is not None:
                st.set("injured", h.injured)
            return line
        if name == "radar":
            from farm.heal import Radar
            rd = Radar(r)
            from peva.hands.events import game_now
            # Thursday / Sunday (game time): keep the finished tasks for Friday / Monday
            rd.hold = bool(self.settings["radar_hold"]) and game_now(st.d.get("offset_h", -2)).weekday() in (3, 6)
            line = rd.run()
            if rd.events:
                st.set("radar_events", rd.events)
            return line
        if name == "train":
            stop = self.reserve_block(r, "szkolenie")
            if stop:
                return stop
            from farm.train import Trainer
            from peva.hands.events import game_now
            t = Trainer(r, self.settings, game_now(st.d.get("offset_h", -2)).weekday())
            line = t.run()
            if t.units:
                st.set("troops", t.units)
            return line
        if name == "freebies":
            from farm.freebies import Freebies
            return Freebies(r, st).run()
        if name == "gifts":
            return f"prezenty sojuszu: odebrano {r.alliance_gifts()}"
        if name == "mail":
            return f"poczta: odebrano {r.mail()}"
        raise ValueError(name)
