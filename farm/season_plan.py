"""Season 2 base model and planner: what to upgrade next with Frost Core and Icebloom.

The operator's idea (17.12): the bot keeps a model of the farm -- what it has, what each
building costs and gives -- and simulates ahead to choose the next step.

Facts (game tables, farm/season_buildings.json, checked against the game 17.12):
  - Frost Core (blue crystal): from killing Snow Leopards / Frostbanes (30 claims a day) and
    season rewards. Smart Greenhouses cost ONLY Frost Core; Bio Lab costs both.
  - Icebloom (white flower): produced by the Smart Greenhouses every hour (Lv.1 410/h,
    Lv.2 760/h, Lv.3 1170/h ...), taken with "Collect Resources"; storage 15M.
  - Virus Resistance comes from the Bio Lab: +60 a level (Lv.1 60, Lv.2 120, Lv.3 180 ...).
    Without it the farm cannot fight the season's creeps -> no Frost Core. So the Bio Lab is
    the goal and the greenhouses are the means (Icebloom for the Bio Lab's growing price:
    Lv.2->3 needs 33,000, Lv.3->4 56,090 ...).

The rule, checked by simulation (simulate()): spend on the Bio Lab whenever it can be paid;
otherwise put Frost Core into a greenhouse only when Icebloom -- not Frost Core -- is what
holds the next Bio Lab level back, and only so much that the Bio Lab's Frost Core is still
there when its Icebloom is.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

DATA = Path(__file__).with_name("season_buildings.json")
BIO = "Bio Lab"
GREENHOUSES = ("Smart Greenhouse Ⅰ", "Smart Greenhouse Ⅱ", "Smart Greenhouse Ⅲ",
               "Smart Greenhouse Ⅳ", "Smart Greenhouse Ⅴ")


def table() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))["buildings"]


@dataclass
class Base:
    """What the farm has now (read from the screen by farm/season.py)."""
    frost_core: float = 0
    icebloom: float = 0
    levels: dict = field(default_factory=dict)      # building name -> level (0 = not built)
    locked: tuple = ("Smart Greenhouse Ⅴ",)         # Greenhouse V: Season Weekly Pass only
    yield_bonus: float = 0.0                         # Mastery "Icebloom Production Up" (17.12: +12 %)

    def level(self, name: str) -> int:
        return int(self.levels.get(name, 0))

    def icebloom_per_h(self, t: dict) -> float:
        base = sum(lv_row(t, g, self.level(g)).get("icebloom_per_h", 0)
                   for g in GREENHOUSES if self.level(g) > 0)
        return base * (1 + self.yield_bonus)

    def resistance(self, t: dict) -> int:
        return lv_row(t, BIO, self.level(BIO)).get("resistance", 0) if self.level(BIO) else 0


def lv_row(t: dict, name: str, lv: int) -> dict:
    return t.get(name, {}).get("levels", {}).get(str(lv), {})


def cost(t: dict, name: str, lv: int) -> dict:
    """The price of Lv.lv -> Lv.lv+1 ({} at the max level)."""
    row = lv_row(t, name, lv)
    if not row or lv >= int(t[name].get("max_level") or 30):
        return {}
    return {"frost_core": row["cost_to_next"].get("frost_core", 0),
            "icebloom": row["cost_to_next"].get("icebloom", 0)}


def can_pay(b: Base, c: dict) -> bool:
    return bool(c) and b.frost_core >= c["frost_core"] and b.icebloom >= c["icebloom"]


def next_step(b: Base, fc_per_h: float, t: dict | None = None) -> tuple[str, str] | None:
    """(building, why) to upgrade now, or None (wait). fc_per_h: Frost Core income now."""
    t = t or table()
    bio = cost(t, BIO, b.level(BIO))
    if b.level(BIO) and can_pay(b, bio):
        return BIO, f"Bio Lab Lv.{b.level(BIO)}→{b.level(BIO) + 1}: +60 odporności"
    if not bio:
        return None
    # what holds the Bio Lab back, in hours
    rate_ib = max(b.icebloom_per_h(t), 1)
    wait_ib = max(0.0, bio["icebloom"] - b.icebloom) / rate_ib
    wait_fc = max(0.0, bio["frost_core"] - b.frost_core) / max(fc_per_h, 1e-6)
    if wait_ib <= wait_fc:
        return None                         # Frost Core is short: every core goes to the lab
    # Icebloom is short: the cheapest greenhouse, if the lab's cores stay covered
    best = None
    for g in GREENHOUSES:
        if g in b.locked or b.level(g) == 0:
            continue
        c = cost(t, g, b.level(g))
        if not can_pay(b, c):
            continue
        left = b.frost_core - c["frost_core"]
        gain = lv_row(t, g, b.level(g) + 1).get("icebloom_per_h", 0) - lv_row(t, g, b.level(g)).get("icebloom_per_h", 0)
        # after it: does Icebloom still hold the lab back longer than the cores it took?
        new_wait_ib = max(0.0, bio["icebloom"] - b.icebloom) / (rate_ib + gain)
        new_wait_fc = max(0.0, bio["frost_core"] - left) / max(fc_per_h, 1e-6)
        if max(new_wait_ib, new_wait_fc) < max(wait_ib, wait_fc):
            score = gain / max(c["frost_core"], 1)
            if best is None or score > best[0]:
                best = (score, g, gain)
    if best:
        _, g, gain = best
        return g, f"{g} Lv.{b.level(g)}→{b.level(g) + 1}: +{gain} Icebloom/h (na Bio Lab)"
    return None


def pay(b: Base, name: str, t: dict) -> None:
    c = cost(t, name, b.level(name))
    b.frost_core -= c["frost_core"]
    b.icebloom -= c["icebloom"]
    b.levels[name] = b.level(name) + 1


def simulate(b: Base, fc_per_h: float, hours: int, t: dict | None = None) -> list[tuple[int, str]]:
    """Run the rule hour by hour: [(hour, building upgraded)]. For checking the plan."""
    t = t or table()
    done = []
    for h in range(hours):
        while True:
            step = next_step(b, fc_per_h, t)
            if step is None:
                break
            pay(b, step[0], t)
            done.append((h, step[0]))
        b.icebloom += b.icebloom_per_h(t)
        b.frost_core += fc_per_h
    return done
