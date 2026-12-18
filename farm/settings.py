"""The farm bot's settings: one small JSON file (farm_settings.json), edited in the panel.

The hands' rule files are kept in step: peva_rules.json (SvS enemy state, bounty
plunder live/test, busterday shield) is what trucks.py / bounty.py read.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

TASK_KEYS = ("events", "chopper", "bounty", "trucks", "gather", "heal", "radar", "freebies", "train", "gifts", "mail", "techs",
             "help")

RESOURCES = {                         # the map search carousel name -> what the panel shows
    "Farmland": "jedzenie",
    "Lumberyard": "drewno",
    "Power": "prąd",
    "Mining": "Zent",
}

def parse_place(x) -> dict | None:
    """{state, x, y, name, on} from a dict, or from the operator's text "773 545 48 obóz"
    ("773:545:48", "#773 X:545 Y:48" too). None when it is not three numbers."""
    import re
    if isinstance(x, dict):
        try:
            p = dict(state=int(x["state"]), x=int(x["x"]), y=int(x["y"]),
                     name=str(x.get("name") or "").strip(), on=bool(x.get("on", True)))
        except (KeyError, TypeError, ValueError):
            return None
    else:
        text = str(x or "")
        # the game's own copy: "Empty Land [#:769 X:486 Y:421]" (operator 09.12) -- the name around it
        m = re.search(r"\[?\s*#\s*:?\s*(\d{1,4})\s*,?\s*X\s*:?\s*(\d{1,4})\s*,?\s*Y\s*:?\s*(\d{1,4})\s*\]?", text, re.I)
        if m:
            name = (text[:m.start()] + " " + text[m.end():]).strip(" -—:|,")
            p = dict(state=int(m.group(1)), x=int(m.group(2)), y=int(m.group(3)), name=" ".join(name.split()), on=True)
        else:
            m = re.match(r"\s*#?\s*(\d{1,4})\D+?(\d{1,4})\D+?(\d{1,4})\s*(.*)$", text)
            if not m:
                return None
            p = dict(state=int(m.group(1)), x=int(m.group(2)), y=int(m.group(3)), name=m.group(4).strip(), on=True)
    if not (1 <= p["state"] <= 9999 and 0 <= p["x"] <= 1500 and 0 <= p["y"] <= 1500):
        return None
    return p


def place_text(p: dict) -> str:
    return f"#{p['state']} · X {p['x']} · Y {p['y']}" + (f" · {p['name']}" if p.get("name") else "")


DEFAULTS = {
    "bot_on": True,                   # the big switch (remembered between starts)
    "tasks": {k: True for k in TASK_KEYS},
    "gather_squads": [1, 2, 3],       # farm account: every squad gathers
    "squad1_after_events": True,      # squad 1 is the rally squad: it gathers once today's rallies are done
    "gather_kinds": ["Farmland", "Lumberyard"],
    "gather_smart": True,
    "gpu_ocr": True,
    "chopper_join": False,            # operator 11.12: no squads to choppers (alliances wait for all), only the end taps
    "ocr_shadow": True,               # plan, sesja 3, W1: second reader (RapidOCR) logs differences; decisions unchanged
    "ocr_primary": "rapid",           # W2 (14.12): the card reads first ("windows" = back to before)
    "radar_hold": True,               # Thursday + Sunday: no radar Claim All (points on Friday / Monday)
    "train_limit": 15000,             # troops: trained only up to this (room left for Friday's points)
    "spend_reserve_m": 100,           # millions: training / healing wait while Zent, food, wood or electricity is below
    "train_friday_full": False,       # on the game's Friday: up to the full room                  # a second reader on the graphics card when Windows OCR reads nothing             # the resource we have least of first (read from the top bar)
    "shield_busterday": True,         # Saturday (game day, from the 03:00 reset): 8h shield all day
    "shield_on_attack": True,         # the screen pulses red (a march at the base): 8h shield
    "svs_enemy_state": None,          # during SvS: plunder only this state (never 772)
    "svs_until": 0,
    "bounty_plunder_live": True,      # False = bounty plunder only tried and written down
    "idle_seconds": 20,               # the bot moves the mouse only after this long without you
    "shield_pause_until": 0,          # "Main łupi": no shield on attack until then (your main plunders the farm)
    "saga_on": True,                  # Survival Saga: squad 1 against the Saga zombies (farm/saga.py)
    "season_on": True,                # Season 2: read Season Buildings, collect Icebloom (farm/season.py)
    "season_upgrade_on": True,        # Season 2: upgrade Bio Lab / greenhouses by farm/season_plan.py (never diamonds)
    "hunt_on": True,                  # Season 2: squad 1 hunts Snow Leopards for Frost Core (farm/hunt.py, 30 a day)
    "walls_on": True,                 # City Walls below 30 %: repair for diamonds (farm/walls.py)
    "chests_on": True,                # "Main łupi": open food / wood Leveled Chests (never orange) up to the target
    "chests_target_m": 200,           # millions of food and of wood each in the base before the main plunders
    # bounty plunder places typed in by the operator: the bot types the coordinates in the game
    # (before the in-game Special list, which stays as a reserve). [{state, x, y, name, on}]
    "bounty_places": [],
    "lang": "pl",
    # the farm account's Sandboxie box (operator 09.12: a 2nd farm account in its own box);
    # "" = the one in config.json (PEva). Its day state, log and reports are kept apart.
    "sandbox": "",
    "sandboxes": [],                  # the boxes used before (to pick from)                     # "pl" / "en": the panel, the log and the reports (restart to switch)
    "recorded": [],                   # tasks taught by a recording: {name, dir, every_h, on}
}


class Settings:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.path = self.root / "farm_settings.json"
        self.d = copy.deepcopy(DEFAULTS)
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        for k, v in raw.items():
            if k == "tasks" and isinstance(v, dict):
                self.d["tasks"].update({t: bool(x) for t, x in v.items() if t in TASK_KEYS})
            elif k in DEFAULTS:
                self.d[k] = v
        self.d["gather_squads"] = sorted({int(n) for n in self.d["gather_squads"] if int(n) in (1, 2, 3)})
        self.d["gather_kinds"] = [k for k in self.d["gather_kinds"] if k in RESOURCES] or ["Farmland"]
        self.d["bounty_places"] = [p for p in (parse_place(x) for x in self.d["bounty_places"]) if p]
        self.d["recorded"] = [dict(name=str(x["name"]), dir=str(x["dir"]), every_h=float(x.get("every_h", 24)),
                                   on=bool(x.get("on", True)))
                              for x in self.d["recorded"] if isinstance(x, dict) and x.get("name") and x.get("dir")]

    def __getitem__(self, key):
        return self.d[key]

    def task_on(self, name: str) -> bool:
        return bool(self.d["tasks"].get(name, False))

    def set_place(self, place: dict, index: int | None = None) -> None:
        """Add (index None) or replace a bounty place; the same coordinates are kept once."""
        places = list(self.d["bounty_places"])
        if index is None:
            places = [p for p in places if (p["state"], p["x"], p["y"]) != (place["state"], place["x"], place["y"])]
            places.append(place)
        else:
            places[index] = place
        self.d["bounty_places"] = places
        self.save()

    def remove_place(self, index: int) -> None:
        del self.d["bounty_places"][index]
        self.save()

    def add_recorded(self, name: str, folder: str, every_h: float = 24) -> None:
        self.d["recorded"] = [x for x in self.d["recorded"] if x["name"] != name] + \
            [dict(name=name, dir=folder, every_h=float(every_h), on=True)]
        self.save()

    def remove_recorded(self, name: str) -> None:
        self.d["recorded"] = [x for x in self.d["recorded"] if x["name"] != name]
        self.save()

    def set(self, key, value) -> None:
        self.d[key] = value
        self.save()

    def set_task(self, name: str, on: bool) -> None:
        self.d["tasks"][name] = bool(on)
        self.save()

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.d, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)
        self.sync_rules()

    def sync_rules(self) -> None:
        """The hands read their rules from peva_rules.json: write ours there."""
        from peva.hands import trucks
        rules = trucks.load_rules(self.root)
        rules.update(svs_enemy_state=self.d["svs_enemy_state"], svs_until=self.d["svs_until"],
                     bounty_plunder_live=bool(self.d["bounty_plunder_live"]),
                     busterday_shield=bool(self.d["shield_busterday"]))
        trucks.save_rules(self.root, rules)
