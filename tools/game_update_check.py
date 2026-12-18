"""After a game update: what changed in the game's data, and does the bot still match it?

1. finds the data bundles in the game folder (read-only) and COPIES the config and the
   localization bundles to badania\\dane\\snapshots\\<date>\\
2. extracts them there (badania\\skrypty\\extract_unity_bundle.py) and decodes every table
   (dump_all_tables.py, the game's xlua.dll copy, a bare Lua state)
3. compares with the previous snapshot: tables added / removed / changed (rows, columns),
   and the texts that were added, removed or reworded
4. checks what the BOT relies on:
     - the Survival Saga powers (farm\\saga_levels.json) -- rebuilt from the new tables
     - the English texts the bot reads on the screen (BOT_TEXTS below)
5. writes badania\\dane\\snapshots\\<date>\\RAPORT.md and remembers the bundles
   (farm\\gameversion.py stops warning)

Run from the project folder when the panel / day log says the game data changed:
  venv\\Scripts\\python.exe tools\\game_update_check.py --dll badania\\dane\\xlua_copy\\xlua.dll
After an update copy xlua.dll again first: it may have changed too.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "badania" / "skrypty"))
from farm import gameversion  # noqa: E402

SNAPS = ROOT / "badania" / "dane" / "snapshots"
SAGA_TABLE = "difficulty_title"          # the Saga difficulty table is the one with these columns
MONSTER_TABLE = "recommend_power_b"      # the world monsters (the Saga zombies' power)
# texts the bot looks for on the screen; a rewording breaks a step
BOT_TEXTS = ["Saga Zombie", "Recommended Power", "Defeat {0}/{1} Saga Zombies to claim", "Survival Saga",
             "Select All", "Troop Capacity", "March", "Attack", "Team Up", "Congratulations!",
             "Claim All", "Battle Rewards", "Explore Treasure", "City Wall", "Durability",
             "Leveled", "Use", "Heal", "Train", "Tap anywhere", "Cleared", "Mail"]


def run(*cmd) -> None:
    print("  >", " ".join(map(str, cmd)))
    subprocess.run([sys.executable, *map(str, cmd)], check=True)


def tables(folder: Path) -> dict[str, dict]:
    """{file stem: {"rows": n, "columns": [...], "data": {...}}} of a decoded snapshot."""
    out = {}
    for f in folder.glob("textasset_*.json"):
        try:
            t = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(t, dict) and isinstance(t.get("index"), dict) and isinstance(t.get("data"), dict):
            out[f.stem] = {"columns": sorted(t["index"]), "rows": len(t["data"]), "t": t}
    return out


def find(tabs: dict, column: str) -> dict | None:
    return next((v["t"] for v in tabs.values() if column in v["columns"]), None)


def rows(t: dict) -> dict[str, dict]:
    idx = {k: str(v["1"]) for k, v in t["index"].items()}
    return {str(r): {k: row.get(c) for k, c in idx.items()} for r, row in t["data"].items()}


def saga_levels(tabs: dict, texts: dict) -> dict:
    s, m = find(tabs, SAGA_TABLE), find(tabs, MONSTER_TABLE)
    if not s or not m:
        return {}
    s, m = rows(s), rows(m)
    out = {}
    for k, x in sorted(s.items(), key=lambda kv: int(kv[0])):
        ids = [i for i in str(x["monster"]).split(";") if i]
        pw = [m[i]["recommend_power"] for i in ids if i in m]
        lo, hi = (int(v) for v in str(x["monster_power"]).split(";"))
        out[k] = {"difficulty": x["difficulty"], "group": x["activity_group"], "season": x["season"],
                  "title": texts.get(str(x["difficulty_title"]), ""), "power_min": lo, "power_max": hi,
                  "zombies": len(ids), "zombie_power": pw if len(pw) == len(ids) else []}
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dll", type=Path, required=True, help="a COPY of the game's xlua.dll")
    ap.add_argument("--game", type=Path, default=gameversion.GAME)
    ap.add_argument("--compare", nargs=2, metavar=("OLD", "NEW"),
                    help="only compare two snapshots (names under badania\\dane\\snapshots)")
    args = ap.parse_args()
    if args.compare:
        old_dir, snap = SNAPS / args.compare[0], SNAPS / args.compare[1]
        return report(old_dir, snap, True, {}, write_levels=False)
    now = gameversion.scan(args.game)
    pick = {n: None for n in now if n.startswith("datatable_config_luatxt") or n.startswith("datatable_lang_localization")}
    if len(pick) < 2:
        print("Nie znalazłam paczek datatable_config_luatxt / datatable_lang_localization w", args.game)
        return 2
    snap = SNAPS / time.strftime("%Y%m%d_%H%M")
    snap.mkdir(parents=True, exist_ok=True)
    print("1. kopie paczek ->", snap)
    for p in args.game.rglob("*.bundle"):
        if p.name in pick:
            shutil.copy2(p, snap / p.name)                   # read-only for the game folder
            pick[p.name] = snap / p.name
    cfg = next(v for k, v in pick.items() if k.startswith("datatable_config"))
    loc = next(v for k, v in pick.items() if k.startswith("datatable_lang"))
    ex = ROOT / "badania" / "skrypty" / "extract_unity_bundle.py"
    print("2. rozpakowanie i odkodowanie")
    run(ex, cfg, "--out", snap / "config")
    run(ex, loc, "--out", snap / "localization", "--localization")
    run(ROOT / "badania" / "skrypty" / "dump_all_tables.py", "--dll", args.dll,
        "--src", snap / "config" / "textassets", "--out", snap / "tables")
    prev = sorted(p for p in SNAPS.iterdir() if p.is_dir() and p != snap and (p / "tables").exists())
    old_dir = prev[-1] if prev else ROOT / "badania" / "dane" / "resource_test_copy"
    return report(old_dir, snap, bool(prev), now)


def match(old_tabs: dict, new_tabs: dict) -> dict[str, str]:
    """new name -> old name. The file names carry the asset's path id, which shifts when
    tables are added (16.12: 446 "new" + 444 "gone" were mostly the same tables): unmatched
    ones are paired by their columns, then the nearest row count."""
    def alike(a, b) -> bool:
        a, b = set(a), set(b)
        return len(a & b) >= 0.5 * len(a | b)
    pairs = {k: k for k in new_tabs if k in old_tabs and alike(new_tabs[k]["columns"], old_tabs[k]["columns"])}
    free_old = [k for k in old_tabs if k not in pairs.values()]
    for k in sorted(set(new_tabs) - set(pairs)):
        cols = new_tabs[k]["columns"]
        same = [o for o in free_old if old_tabs[o]["columns"] == cols]
        if same:
            o = min(same, key=lambda o: abs(old_tabs[o]["rows"] - new_tabs[k]["rows"]))
            pairs[k] = o
            free_old.remove(o)
    return pairs


def report(old_dir: Path, snap: Path, prev: bool, now: dict, write_levels: bool = True) -> int:
    texts = json.loads((snap / "localization" / "localization.json").read_text(encoding="utf-8"))
    old_tabs = tables(old_dir / "tables" if prev else old_dir / "static_runtime" / "all")
    old_loc_f = (old_dir / "localization" / "localization.json") if prev else \
        old_dir / "extracted_localization" / "localization.json"
    old_texts = json.loads(old_loc_f.read_text(encoding="utf-8")) if old_loc_f.exists() else {}
    new_tabs = tables(snap / "tables")

    print("3. porównanie z", old_dir.name)
    rep = [f"# Aktualizacja gry — {time.strftime('%d.%m.%Y %H:%M')}", "",
           f"Porównanie: `{old_dir.name}` → `{snap.name}`", ""]
    pairs = match(old_tabs, new_tabs)
    added = sorted(set(new_tabs) - set(pairs))
    gone = sorted(set(old_tabs) - set(pairs.values()))
    diff = []
    for k in sorted(pairs):
        a, b = old_tabs[pairs[k]], new_tabs[k]
        if a["columns"] != b["columns"] or a["rows"] != b["rows"] or a["t"]["data"] != b["t"]["data"]:
            cols = sorted(set(b["columns"]) - set(a["columns"]))
            diff.append(f"- `{k}`: wiersze {a['rows']} → {b['rows']}" + (f", nowe kolumny: {', '.join(cols)}" if cols else ""))
    rep += [f"## Tabele: {len(diff)} zmienionych, {len(added)} nowych, {len(gone)} usuniętych", ""] + diff[:200]
    rep += [f"- nowa: `{k}` ({new_tabs[k]['rows']} wierszy; {', '.join(new_tabs[k]['columns'][:12])})" for k in added[:100]]
    rep += [f"- usunięta: `{k}`" for k in gone[:100]]
    t_new = [k for k in texts if k not in old_texts]
    t_chg = [k for k in texts if k in old_texts and texts[k] != old_texts[k]]
    rep += ["", f"## Teksty: {len(t_new)} nowych, {len(t_chg)} zmienionych", ""]
    rep += [f"- nowy {k}: {texts[k][:120]}" for k in t_new[:600]]
    rep += [f"- zmieniony {k}: „{old_texts[k][:60]}” → „{texts[k][:60]}”" for k in t_chg[:150]]

    print("4. to, na czym polega bot")
    values = set(texts.values())
    missing = [t for t in BOT_TEXTS if t not in values and not any(t in v for v in values)]
    rep += ["", "## Bot", "", "Teksty, których bot szuka na ekranie: " +
            ("wszystkie są w grze" if not missing else "BRAK: " + ", ".join(missing))]
    levels = saga_levels(new_tabs, texts)
    old_levels_f = ROOT / "farm" / "saga_levels.json"
    try:
        old_levels = json.loads(old_levels_f.read_text(encoding="utf-8"))["difficulties"]
    except (OSError, ValueError, KeyError):
        old_levels = {}
    if not levels:
        rep.append("Saga: NIE znalazłam tabeli poziomów (kolumna difficulty_title) — sprawdzić ręcznie")
    elif levels != old_levels and write_levels:
        ch = [k for k in levels if levels[k] != old_levels.get(k)]
        rep.append(f"Saga: zmienione poziomy {', '.join(ch[:20])} — farm\\saga_levels.json zaktualizowany")
        old_levels_f.write_text(json.dumps({"source": f"game data {snap.name}", "difficulties": levels},
                                           indent=1, ensure_ascii=False), encoding="utf-8")
    else:
        rep.append("Saga: moce zombie bez zmian")
    (snap / "RAPORT.md").write_text("\n".join(rep) + "\n", encoding="utf-8")
    if now:
        gameversion.remember(now, snap.name)
    print("5. raport:", snap / "RAPORT.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
