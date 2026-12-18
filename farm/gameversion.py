"""Did the game update? A cheap look at the game's data bundles (names, sizes, dates).

The config bundle's name carries a content hash (datatable_config_luatxt_<hash>.bundle):
a new hash = new tables = maybe new mechanics. The bot only LOOKS at file names and sizes
(read-only, nothing opened); the full check (copy, decode, compare) is
tools\\game_update_check.py, run by hand when this says something changed.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GAME = Path(r"C:\Sandbox\doktorb\PEva\drive\D\AppData\PEva\Game")
MANIFEST = ROOT / "badania" / "dane" / "game_bundles.json"     # the last checked state
WATCH = ("datatable_", "lang_")                                  # tables and texts


def scan(game: Path = GAME) -> dict[str, list]:
    """{bundle name: [size, mtime]} of the data bundles under the game folder."""
    out: dict[str, list] = {}
    if not game.exists():
        return out
    for p in game.rglob("*.bundle"):
        if p.name.startswith(WATCH):
            try:
                st = p.stat()
            except OSError:
                continue
            out[p.name] = [st.st_size, int(st.st_mtime)]
    return out


def changed(game: Path = GAME, manifest: Path = MANIFEST) -> list[str]:
    """What differs from the last full check: [] = same game data (or nothing to compare)."""
    now = scan(game)
    try:
        before = json.loads(manifest.read_text(encoding="utf-8"))["bundles"]
    except (OSError, ValueError, KeyError):
        return []
    diff = [f"nowy: {n}" for n in now if n not in before]
    diff += [f"zniknął: {n}" for n in before if n not in now]
    diff += [f"zmieniony: {n}" for n in now if n in before and now[n][0] != before[n][0]]
    return diff


def remember(bundles: dict, version: str, manifest: Path = MANIFEST) -> None:
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({"version": version, "bundles": bundles}, indent=1), encoding="utf-8")
