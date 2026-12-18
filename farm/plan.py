"""The day plan: every task, what the game's own counters say is left, and when
each task was last checked. Pure functions over the day state (farm_state.json),
so the panel and the tests see the same thing.

Where the counters come from (screens in docs/liczniki/):
  Rajdy x/5, Furylord x/4 ...... Event Center (events.py counts the marches it sends)
  Bounty: kolejka x/6, pomoc x/5, plądrowanie x/5 ... the Bounty Missions panel header
  Trucki: plądrowanie x/4 ...... Others' Trucks "Plunders Today x/4"
  Trucki: własne x/4 ........... My Truck "Today's Trade Count x/4"
  Datki: zostało x/20 .......... the tech window "Attempts Left: x/20" (Zent button)
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

# task -> (label, how often it is looked at again)
TASKS = {
    "events": ("Eventy (rajdy, Furylord, nagrody, sklepy, VIP)", 15 * 60),
    "bounty": ("Bounty (pomoc, misje, plądrowanie)", 2 * 3600),
    "trucks": ("Trucki (plądrowanie i własne)", 3600),
    "gather": ("Zbieranie surowców", 30 * 60),
    "gifts": ("Prezenty sojuszu", 4 * 3600),
    "mail": ("Poczta", 4 * 3600),
    "techs": ("Datki na technologie (Zent)", 3 * 3600),
    "heal": ("Leczenie wojsk (po max 1 h)", 3600),
    "chopper": ("Chopper sojuszu (Explore Treasure)", 20 * 60),   # + at once when the chat line shows it
    "radar": ("Radar: Claim All", 4 * 3600),
    "freebies": ("Darmowe nagrody (Idle, VIP, sklep, Hot Events)", 3 * 3600),
    "train": ("Szkolenie wojsk (do limitu)", 2 * 3600),
}
ORDER = ("events", "chopper", "bounty", "trucks", "gather", "heal", "radar", "freebies", "train", "gifts", "mail", "techs")

DONE, TODO, OFF, AGAIN = "✅", "⏳", "➖", "🔁"


@dataclass
class Row:
    task: str          # which runner task does it
    label: str
    mark: str          # DONE / TODO / OFF / AGAIN
    counter: str       # "3/5", "zostało 4/20", ""
    note: str = ""     # "sprawdzone 12:40", "w niedzielę nie ma"


def recorded_ok(line: str) -> bool:
    """A recorded task's result line: every step went through ("kroków 7/7")."""
    import re
    m = re.search(r"kroków (\d+)/(\d+)", line or "")
    return bool(m) and int(m.group(2)) > 0 and m.group(1) == m.group(2)


def _n(d: dict, key: str):
    v = d.get(key)
    return None if v is None else int(v)


def _seen(d: dict, task: str) -> str:
    c = (d.get("checked") or {}).get(task)
    return f"sprawdzone {dt.datetime.fromtimestamp(c['at']):%H:%M}" if c else "jeszcze nie sprawdzone"


def rows(d: dict, tasks_on: dict, weekday: int, recorded=(), saga_on: bool = True) -> list[Row]:
    """weekday: the GAME day (Monday = 0; the day starts at the 03:00 reset).
    recorded: tasks taught by a recording ({name, every_h, on})."""
    out: list[Row] = []

    def add(task, label, done, counter="", note=None, off_note=""):
        if not tasks_on.get(task, True):
            out.append(Row(task, label, OFF, counter, "wyłączone w ustawieniach"))
        else:
            out.append(Row(task, label, DONE if done else TODO, counter,
                           note if note is not None else _seen(d, task)))

    r, f = _n(d, "rallies") or 0, _n(d, "fury") or 0
    add("events", "Rajdy Boomer", r >= 5, f"{r}/5")
    if weekday == 6:
        out.append(Row("events", "Furylord", OFF, "", "w niedzielę go nie ma"))
    else:
        add("events", "Furylord", f >= 4, f"{f}/4")
    saga = "Survival Saga (oddział 1)"     # weekly, farm/saga.py; the row is always there (15.12)
    at = (f"sprawdzone {dt.datetime.fromtimestamp(d['saga_at']):%H:%M}" if d.get("saga_at") else "")
    if not saga_on:
        out.append(Row("events", saga, OFF, "", "wyłączone w ustawieniach"))
    elif not d.get("saga_top"):
        if d.get("saga_at"):
            out.append(Row("events", saga, AGAIN, "", f"{at} — {d.get('saga_line', '')}"))
        else:
            out.append(Row("events", saga, TODO, "", "jeszcze nie sprawdzone"))
    else:
        done, top = int(d.get("saga_done") or 0), int(d["saga_top"])
        stop = d.get("saga_stop")
        note = (f"koniec na dziś: {stop}" if stop else
                f"{at} — {d.get('saga_line', '')}" if d.get("saga_at") else "")
        # done only when 15/15 is confirmed (read twice or the last mail won): operator 15.12
        out.append(Row("events", saga, DONE if d.get("saga_complete") else AGAIN, f"{done}/{top}", note))
    add("events", "Nagrody zadań wydarzeń", bool(d.get("tasks_claimed")))
    add("events", "Sklep: darmowe skrzynki", bool(d.get("shop_done")))
    add("events", "VIP: Claim + Daily Freebies", bool(d.get("vip_ok")))
    add("events", "Sklep VIP: darmowe + paliwo za Zent", bool(d.get("vip_shop_ok")), f"paliwo {d.get('fuel', 0)}/2")

    q, a, p = _n(d, "bounty_queue"), _n(d, "bounty_assist"), _n(d, "bounty_plunders")
    if not tasks_on.get("bounty", True):
        out.append(Row("bounty", "Bounty: misje w toku", OFF, "", "wyłączone w ustawieniach"))
    elif d.get("bounty_done"):             # every card PERFECT: today's missions are finished
        out.append(Row("bounty", "Bounty: misje", DONE, "wszystkie", "nowe misje jutro o 00:00 czasu gry"))
    else:                                  # 3 queues x 2 missions at once: looked at every 2 h
        out.append(Row("bounty", "Bounty: misje w toku", AGAIN if (d.get("checked") or {}).get("bounty") else TODO,
                       f"{q if q is not None else '?'}/6", _seen(d, "bounty")))
    add("bounty", "Bounty: pomoc sojusznikom", a is not None and a >= 5, f"{a if a is not None else '?'}/5")
    add("bounty", "Bounty: plądrowanie", (p or 0) >= 5, f"{p if p is not None else '?'}/5")

    tp, tm = _n(d, "trucks_plunders"), _n(d, "trucks_trade")
    add("trucks", "Trucki: plądrowanie", tp is not None and tp >= 4, f"{tp if tp is not None else '?'}/4")
    add("trucks", "Trucki: własne wysłane", tm is not None and tm >= 4, f"{tm if tm is not None else '?'}/4")

    # these come back all day (donation attempts refill, the wounded, radar events, mail...):
    # never "done", only when they were last looked at and what the game's counter said
    left = _n(d, "tech_left")
    for task, label, counter in (
            ("techs", "Datki na technologie (odnawiają się)", f"zostało {left}/20" if left is not None else ""),
            ("gather", "Zbieranie surowców", ""),
            ("heal", "Leczenie wojsk (po max 1 h)",
             f"ranni {d['injured']}" if d.get("injured") is not None else ""),
            ("radar", "Radar: Claim All", f"zdarzenia {d['radar_events']}" if d.get("radar_events") else ""),
            ("chopper", "Chopper sojuszu (Explore Treasure)",
             f"końcówek {d['chopper_taps']}" if d.get("chopper_taps") else ""),
            ("freebies", "Darmowe nagrody (Idle, VIP, sklep, Hot Events)", ""),
            ("train", "Szkolenie wojsk (do limitu)", f"wojsko {d['troops']}" if d.get("troops") else ""),
            ("gifts", "Prezenty sojuszu", ""), ("mail", "Poczta", "")):
        if not tasks_on.get(task, True):
            out.append(Row(task, label, OFF, "", "wyłączone w ustawieniach"))
        else:
            c = (d.get("checked") or {}).get(task)
            out.append(Row(task, label, AGAIN if c else TODO, counter, _seen(d, task)
                           + (" — " + c["line"] if c and c.get("line") else "")))
    for rec in recorded:
        task = "rec:" + rec["name"]
        c = (d.get("checked") or {}).get(task)
        label = f"Nagrane: {rec['name']}"
        if not rec.get("on", True):
            out.append(Row(task, label, OFF, "", "wyłączone"))
            continue
        daily = float(rec.get("every_h", 24)) >= 24
        ok = bool(c) and recorded_ok(c.get("line", ""))
        mark = (DONE if daily else AGAIN) if ok else TODO
        every = "raz dziennie" if daily else f"co {float(rec['every_h']):g} h"
        out.append(Row(task, label, mark, every, _seen(d, task) + (" — " + c["line"] if c else "")))
    return out


def finished_today(d: dict, plunder_live: bool = True) -> set[str]:
    """Tasks with nothing left until the game's day resets: not looked at again today.
    Bounty: all missions finished (PERFECT), assist 5/5 and plunder 5/5 (operator 09.12)."""
    out = set()
    a, p = _n(d, "bounty_assist"), _n(d, "bounty_plunders")
    if d.get("bounty_done") and (a or 0) >= 5 and ((p or 0) >= 5 or not plunder_live):
        out.add("bounty")
    return out


def todo_tasks(d: dict, tasks_on: dict, weekday: int, recorded=()) -> list[str]:
    """Tasks with something still open today, in the order they are done."""
    rs = rows(d, tasks_on, weekday, recorded)
    open_ = {r.task for r in rs if r.mark == TODO}
    return [t for t in ORDER if t in open_] + [r.task for r in rs if r.task.startswith("rec:") and r.mark == TODO]


def task_label(task: str) -> str:
    return f"nagrane: {task[4:]}" if task.startswith("rec:") else TASKS[task][0]


GROUPS = {"events": "Eventy", "bounty": "Bounty", "trucks": "Trucki", "techs": "Codziennie",
          "gather": "Codziennie", "heal": "Codziennie", "radar": "Codziennie", "gifts": "Codziennie",
          "chopper": "Codziennie", "freebies": "Codziennie", "train": "Codziennie",
          "mail": "Codziennie"}


def group_of(task: str) -> str:
    return "Z nagrań" if task.startswith("rec:") else GROUPS.get(task, "Inne")


def _counts(r: Row) -> bool:
    """Done for the bar: DONE, or a repeating task -- not the Saga while zombies are left
    (operator 15.12: "21 of 21 done" with the Saga at 6/15 looked finished)."""
    if r.label.startswith("Survival Saga"):
        return r.mark == DONE
    return r.mark in (DONE, AGAIN)


def progress(d: dict, tasks_on: dict, weekday: int, recorded=(), saga_on: bool = True) -> tuple[int, int]:
    rs = [r for r in rows(d, tasks_on, weekday, recorded, saga_on) if r.mark != OFF]
    return sum(_counts(r) for r in rs), len(rs)


def summary(d: dict, tasks_on: dict, weekday: int, recorded=()) -> str:
    rs = [r for r in rows(d, tasks_on, weekday, recorded) if r.mark != OFF]
    done = sum(_counts(r) for r in rs)
    return f"{done}/{len(rs)} zrobione"
