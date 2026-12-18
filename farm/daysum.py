"""The day in short: what the farm got done in one game day (03:00 -> 03:00).

From the day state: the game's own counters (rallies, plunders ...) and every task's
result line (runner.mark_checked keeps them in d["results"]); from diagnostics/zasoby.csv:
how the stocks changed. Written into the day's report before the reset and shown
in the panel's "Raporty dni" for today so far.
"""
from __future__ import annotations

import re
import time
from pathlib import Path

from farm import resources
from peva.hands.routines import fmt_stock


RX_GATHER = r"wysłano (\d+)"
RX_TECHS = r"datki na technologie: (\d+)"
RX_GOT = r"odebrano (\d+)"


def _sum(lines, rx) -> int:
    return sum(int(m.group(1)) for ln in lines for m in [re.search(rx, ln)] if m)


def _count(lines, rx) -> int:
    return sum(1 for ln in lines if re.search(rx, ln))


def lines(d: dict, hist=None, start: float | None = None, end: float | None = None) -> list[str]:
    res = [x for x in (d.get("results") or []) if isinstance(x, (list, tuple)) and len(x) >= 3]
    by = {}
    for _, name, line in res:
        by.setdefault(name, []).append(str(line))
    out = []

    # the stocks over the day
    if hist:
        h = [x for x in hist if (start is None or x[0] >= start) and (end is None or x[0] <= end)]
        if len(h) >= 2:
            a, b = h[0][1], h[-1][1]
            out.append("Zasoby (od pierwszego do ostatniego zapisu dnia): " + ", ".join(
                f"{resources.PL[k]} {'+' if b[k] >= a[k] else '−'}{fmt_stock(abs(b[k] - a[k]))}" for k in resources.KINDS))

    def n(key):
        v = d.get(key)
        return v if isinstance(v, int) else None

    fights = [f"rajdy {n('rallies') or 0}/5", f"Furylord {n('fury') or 0}/4"]
    out.append("Walki: " + ", ".join(fights))
    out.append("Bounty: plądrowanie {}/5, pomoc {}/5{}".format(
        n("bounty_plunders") if n("bounty_plunders") is not None else "?",
        n("bounty_assist") if n("bounty_assist") is not None else "?",
        ", misje skończone" if d.get("bounty_done") else ""))
    out.append(f"Trucki: plądrowanie {n('trucks_plunders') or 0}/4, własne {n('trucks_trade') or 0}/4")

    heal = by.get("heal", [])
    out.append(f"Leczenie: wysłane {_count(heal, r'leczenie: wysłane na')}×, "
               f"wstrzymane (zapas) {_count(heal, r'wstrzymane — zapas')}×")
    ch = by.get("chopper", [])
    out.append(f"Chopper: znalezione {_count(ch, r'^chopper #')}, "
               f"z wysłanym oddziałem {_count(ch, r'wysłany wolny oddział')}, końcówki {_count(ch, r'końcówka —')}")
    out.append(f"Zbieranie: wysłane oddziały {_sum(by.get('gather', []), RX_GATHER)}")
    train = by.get("train", [])
    out.append(f"Szkolenie: rozpoczęte partie {_count(train, r'rozpoczęte partie')}")
    out.append(f"Datki: {_sum(by.get('techs', []), RX_TECHS)} · "
               f"prezenty: {_sum(by.get('gifts', []), RX_GOT)} · "
               f"poczta: {_sum(by.get('mail', []), RX_GOT)}")
    free = []
    for ln in by.get("freebies", []):
        m = re.match(r"darmowe nagrody: (.*)", ln)
        if m and m.group(1) != "nic nowego":
            for part in m.group(1).split(", "):
                p = part.split(":")[0].strip()
                if p and p not in free:
                    free.append(p)
    out.append("Darmowe nagrody: " + (", ".join(free) if free else "nic"))
    if d.get("shields_used"):
        out.append(f"Tarcza 8h użyta: {d['shields_used']}×")
    fails = int(d.get("failures") or 0)
    out.append(f"Nieudane kroki (zrzuty w diagnostics): {fails}")
    if start is not None:
        why = problems(start, end)
        if why:
            out.append("Nieudane kroki — przyczyny (najczęstsze, z logu):")
            out.extend("  " + x for x in why)
    return out


# what a failed step says in the activity log (the log is in the panel's language)
PROBLEM = re.compile(r"don't know|did not|not read|stopped|can't|I don't see|failed|unreadable|Error\b|"
                     r"nie wiem|nie udało|nie dało|nie odczyt|przerwane|nie widzę|nie doszłam|nie otworzył", re.I)
BENIGN = re.compile(r"Claim All|nothing new|nic nowego|everything done|already|już", re.I)
WHOLE_BENIGN = re.compile(r"no button — everything done for today|przycisku nie ma — na dziś wszystko zrobione", re.I)
LOGS = Path(__file__).resolve().parents[1] / "diagnostics"


def problems(start: float, end: float | None = None, folder: Path = LOGS, top: int = 8) -> list[str]:
    """The day's failed steps by cause, from the activity logs (operator 15.12: "67 failed
    steps" said nothing -- 270 of them were one programming error). Each cause: how many
    times, the first and the last time. Numbers in a cause are folded ("3/4" -> "#/#")."""
    end = end or time.time()
    seen: dict[str, list] = {}
    days = sorted({time.strftime("%Y-%m-%d", time.localtime(x)) for x in (start, end, (start + end) / 2)})
    for day in days:
        path = folder / f"farm_activity_{day}.log"
        try:
            text = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for ln in text:
            m = re.match(r"(\d\d:\d\d:\d\d)\s+(?:WYNIK|RESULT)?:?\s*(.*)", ln)
            if not m or "WYNIK" not in ln and "RESULT" not in ln:
                continue
            try:
                at = time.mktime(time.strptime(f"{day} {m.group(1)}", "%Y-%m-%d %H:%M:%S"))
            except ValueError:
                continue
            if not (start <= at < end):
                continue
            if WHOLE_BENIGN.search(m.group(2)):     # trucks "did not open | no button —
                continue                            # everything done for today": nothing wrong
            for part in re.split(r"[|;]", m.group(2)):
                part = re.sub(r"\s*saved: .*|\s*zapisano: .*", "", part).strip()
                if not part or not PROBLEM.search(part) or BENIGN.search(part):
                    continue
                key = re.sub(r"\d[\d.,:]*", "#", part)[:90]
                rec = seen.setdefault(key, [0, at, at])
                rec[0] += 1
                rec[2] = at
    rank = sorted(seen.items(), key=lambda kv: -kv[1][0])[:top]
    hm = lambda x: time.strftime("%H:%M", time.localtime(x))   # noqa: E731
    return [f"{n}× {k} ({hm(a)}" + (f"–{hm(b)})" if b - a >= 60 else ")") for k, (n, a, b) in rank]


def one_line(d: dict) -> str:
    """For the log: the shortest form."""
    heal = [x[2] for x in (d.get("results") or []) if len(x) >= 3 and x[1] == "heal"]
    return (f"plądrowanie bounty {d.get('bounty_plunders', '?')}/5, trucki {d.get('trucks_plunders', 0)}/4, "
            f"leczenia {_count(heal, r'leczenie: wysłane na')}, nieudane kroki {int(d.get('failures') or 0)}")
