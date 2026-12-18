"""Which game window is on the screen, by its characteristic texts.

The eyes (peva/eyes) tell only BAZA / MAPA / CZAT. Every time the bot reads a whole
frame anyway, `where(words)` names the window from words that only it has
("Hospital" + "Select all", "Buff Info" + "Peace Shield", the shop's tab bar ...).
It costs nothing extra (no OCR of its own) and is shown on the panel, in the
activity log and in every failure note, so it is clear where the bot was.

The texts were taken from the bot's own failure notes (diagnostics/routine_*.txt)
and the operator's recordings, 09-10.12.2026. OCR breaks words ("Cöiitinue",
"DMGDea1t", "Ra ar"), so keys are short, distinctive pieces looked for in all the
read text glued together (lower case, letters and digits only).
"""
from __future__ import annotations

from peva.hands.verify import _norm

# (Polish name, keys, how many keys must be there). The first screen that has
# enough keys wins, so the narrower windows come before the wider ones.
SCREENS: tuple[tuple[str, tuple[str, ...], int], ...] = (
    ("Rozłączenie", ("reconnect", "connectionerror", "networkerror", "disconnected"), 1),
    ("Czat", ("notice", "privatecha", "friendpost", "taptoentertext", "worldchat"), 2),   # players write anything: first
    ("Raport bitwy", ("victory", "defeat", "dmgdea", "dmgtaken"), 2),
    ("Nagrody", ("congrat", "tapanywhere", "tapblankarea"), 1),        # OCR: "Congrat" (15.12)
    ("Wywiad (atak)", ("personalintel", "attackfrom", "ignoreall", "myintel"), 1),
    ("Tarcza / Buff Info", ("buffinfo", "peaceshield", "warfrenzy", "shelter", "buffeffects"), 2),
    ("Szpital", ("hospital", "selectall", "medicalaid", "autohelp", "heal"), 2),
    ("Poczta", ("mail", "report", "favorite", "readclaim"), 2),
    ("Radar", ("radar", "massiveresource", "instantlyreplenish"), 1),
    ("Sklep VIP", ("timelimited", "refreshes", "exchanged"), 1),
    ("VIP", ("exclusivebuffs", "viplevel", "vippoints"), 1),
    ("Sklep", ("dailysale", "heroesrally", "supersupplies", "weeklydeal", "mustbuy",
               "constructionqueue", "vipexclusives", "dailyfreebies", "limit", "heroe"), 2),
    ("Hot Events", ("hotevents",), 1),
    ("Eksploracja (Idle)", ("areaexploration", "idlereward", "explorationreward"), 1),
    ("Mapa stanu (oddalona)", ("alliancetp", "rules", "creep", "state7"), 2),
    ("Okienko miasta", ("owner", "capturebuff", "initiallycaptured", "unitsrecommended"), 2),
    ("Budynki sezonu", ("smartgreen", "biolab", "collectresources", "seasonbuildings", "icebloomyield",
                        "seasonglory", "seasonweeklypass"), 2),
    ("Ciężarówki", ("mytruck", "escort", "trucks"), 1),
    ("Bounty", ("bounty", "plunder", "mission"), 1),
    ("Auto Team-Up", ("autoteamup", "teamupjoiner"), 1),
    ("Event Center", ("eventcenter", "furylord", "newrecord"), 1),
    ("Okienko zombie / pola", ("killreward", "recommendedpower", "gather"), 1),
    ("Wyszukiwanie celów", ("freeattempts", "toobtain"), 1),       # map names (Gold Mine ...) are no proof
    ("Sojusz", ("alliancetechs", "alliancemembers", "alliancelogs", "allianceannouncement",
                "noallianceannouncement", "help", "gifts", "manage", "rankings"), 3),
    ("Szkolenie wojsk", ("training", "trainingqueue", "upgradeunits"), 1),
)

EN = {
    "Rozłączenie": "Disconnected", "Raport bitwy": "Battle report", "Nagrody": "Rewards",
    "Wywiad (atak)": "Intel (attack)", "Tarcza / Buff Info": "Shield / Buff Info", "Szpital": "Hospital",
    "Radar": "Radar", "Sklep VIP": "VIP shop", "VIP": "VIP", "Sklep": "Shop", "Hot Events": "Hot Events",
    "Eksploracja (Idle)": "Exploration (Idle)", "Okienko miasta": "City popup", "Bounty": "Bounty",
    "Ciężarówki": "Trucks", "Budynki sezonu": "Season Buildings", "Event Center": "Event Center", "Okienko zombie / pola": "Zombie / tile popup",
    "Wyszukiwanie celów": "Target search", "Poczta": "Mail", "Auto Team-Up": "Auto Team-Up", "Sojusz": "Alliance",
    "Szkolenie wojsk": "Training", "Czat": "Chat",
    "Mapa stanu (oddalona)": "State map (zoomed out)",
}


def where(words) -> str | None:
    """The Polish name of the window the words were read from, or None (the plain base /
    map, or a window not known yet)."""
    blob = _norm(" ".join((w.text or "") for w in words))
    if not blob:
        return None
    for name, keys, need in SCREENS:
        if sum(1 for k in keys if k in blob) >= need:
            return name
    return None
