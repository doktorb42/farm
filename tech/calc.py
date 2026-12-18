"""Times from the tech stats.

Last Z divides a base time by (1 + all speed bonuses): 17.12 Smart Greenhouse I 2->3 showed
"Duration 00:59:12" (the base, = the game table's 3552 s) and 00:17:54 on its Upgrade button;
4->5 showed 01:25:15 and 00:25:46 -- both x0.302, i.e. +231 % in all. Tech gives only +75 %
Construction Speed; the rest is VIP, the Secretary of Construction and other buffs that come and
go. So: the tech alone is the floor (the slowest it can be), the last measured speed is what
the bot uses, and every upgrade window measures it again.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

STATS = Path(__file__).resolve().parent / "stats.json"
FREE_SPEEDUP_S = 107 * 60            # Sophia's free structure speedup (operator: <= 107 min works)
MEASURED_MAX_AGE_S = 24 * 3600       # buffs change: a measured speed older than this is not used


def stats() -> dict:
    try:
        return json.loads(STATS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def stat(name: str, default: float = 0.0) -> float:
    for group in stats().values():
        if isinstance(group, dict) and name in group:
            return float(group[name])
    return default


def with_speed(base_s: float, speed_pct: float) -> float:
    """A base time with a speed bonus of `speed_pct` % (the game's formula)."""
    return base_s / (1 + speed_pct / 100)


def measured_speed(base_s: float, real_s: float) -> float | None:
    """The total speed % the game applied: base "Duration" vs the time on the button."""
    if base_s <= 0 or real_s <= 0 or real_s > base_s:
        return None
    return (base_s / real_s - 1) * 100


def learn(store: dict, kind: str, base_s: float, real_s: float) -> float | None:
    """Remember the speed a window showed (kind: "construction", "research", ...)."""
    pct = measured_speed(base_s, real_s)
    if pct is not None:
        store.setdefault("speed_measured", {})[kind] = [round(pct, 1), round(time.time())]
    return pct


def speed(store: dict | None, kind: str = "construction") -> float:
    """The speed % to use: the last measured one (fresh), else the tech's own."""
    m = (store or {}).get("speed_measured", {}).get(kind)
    if m and time.time() - m[1] < MEASURED_MAX_AGE_S:
        return float(m[0])
    return stat({"construction": "Construction Speed", "research": "Research Speed",
                 "training": "Unit Training Speed", "healing": "Healing Speed"}.get(kind, ""), 0.0)


def build_time(base_s: float, store: dict | None = None) -> float:
    return with_speed(base_s, speed(store, "construction"))


def free_finish(real_s: float) -> bool:
    """Does Sophia's free speedup finish it at once?"""
    return real_s <= FREE_SPEEDUP_S


def free_at(real_s: float, start: float | None = None) -> float:
    """When the time left drops to 107 min (the free speedup then finishes it)."""
    return (start or time.time()) + max(0.0, real_s - FREE_SPEEDUP_S)


def gather_speed(kind: str) -> float:
    return stat(f"{kind} Gathering Speed", 0.0)


def fmt(s: float) -> str:
    s = int(round(s))
    h, m = divmod(s // 60, 60)
    return f"{h} h {m:02d} min" if h else f"{m} min"
