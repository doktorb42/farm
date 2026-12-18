"""Tidy up farmLastZ: git repository + move the game-file experiments.

By default only SHOWS what it would do.  Run it with --wykonaj to do it.

    venv\\Scripts\\python.exe tools\\porzadki.py            podgląd
    venv\\Scripts\\python.exe tools\\porzadki.py --wykonaj  wykonaj

Steps (with --wykonaj):
1. git init + .gitignore + first commit "Stan przed porządkami" - so every
   later change can be undone (needs Git for Windows; --bez-gita skips it).
2. Moves the one-off experiments out of the main folder into badania\\:
   skrypty\\ (scripts), dane\\ (game-file copies and results),
   zewnetrzne\\ (third-party tools).  The bot does not use any of them.
3. Second commit "Porządki: eksperymenty do badania\\".

Nothing is deleted.  The bot's own files (main.py, farm\\, peva\\, config and
state .json files, diagnostics\\) are not touched.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

MOVES = {
    "badania/skrypty": [
        "analyze_goods_runtime.py", "analyze_static_rewards.py",
        "build_static_game_catalog.py", "build_static_item_catalog.py",
        "decrypt_config_db.py", "dump_lua_table.py", "extract_unity_bundle.py",
        "find_catalog_matches.py", "inspect_config_state.py", "inspect_lua53.py",
        "make_icon_sheet.py", "match_screenshot_icons.py", "match_static_ids.py",
        "template_match_icons.py", "test_xlua_runtime.py", "try_lua_headers.py",
    ],
    "badania/dane": [
        "resource_test_copy", "lua_header_trials", "config_state_schema.json",
        "static_db_id_matches.json", "goods_patched_header.luac",
        "goods_patched_header2.luac", "goods_patched_header3.luac",
    ],
    "badania/zewnetrzne": [
        "tools/Il2CppDumper", "tools/Il2CppDumper.zip", "tools/il2cpp_dump",
        "tools/unluac_2023_11_05.jar", "tools/unluac_2025_12_23.jar",
        "tools/unluac_src", "tools/unluac_test.jar",
    ],
}

GITIGNORE = """\
# Python
venv/
__pycache__/
*.pyc

# bot: logs, screenshots, recordings and day state (change all the time)
diagnostics/
farm_state*.json

# copies of the game database: private chats and other players' data
scan/test_copy/
scan/output/
scan/live_output/
scan/test_output/
scan/playground/
*.db
*.db-wal
*.db-shm

# YOLO data (exported game graphics, generated datasets, screenshots)
yolo/assets/
yolo/dataset_synthetic/
yolo/backgrounds/
yolo/*.items.*

# game files and third-party tools (large, not ours) - new and old places
badania/dane/
badania/zewnetrzne/
resource_test_copy/
lua_header_trials/
tools/Il2CppDumper/
tools/il2cpp_dump/
tools/unluac_src/
*.bundle
*.luac
*.jar
*.zip

# editor / extension leftovers
.github/modernize/.runtime/
"""

README_BADANIA = """\
# badania

Jednorazowe eksperymenty z plikami gry (13–14.12.2026). Bot z nich nie korzysta.

| Folder | Co |
|---|---|
| `skrypty\\` | skrypty prób: odczyt bazy, tabele Lua, katalogi przedmiotów, dopasowanie ikon |
| `dane\\` | kopie plików gry i wyniki (m.in. `resource_test_copy\\goods_runtime.json`, z którego powstaje `scan\\game_items_en.json`) |
| `zewnetrzne\\` | narzędzia innych autorów (Il2CppDumper, unluac) |

Skrypty były pisane do uruchamiania z głównego folderu projektu; po przeniesieniu
część ścieżek w nich (np. `resource_test_copy\\...`) trzeba zamienić na
`badania\\dane\\resource_test_copy\\...`.

`dane\\` i `zewnetrzne\\` nie trafiają do gita (`.gitignore`): to pliki gry i cudze programy.
"""


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, check=check,
                          capture_output=True, text=True)


def has_git() -> bool:
    try:
        git("--version")
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


def plan() -> list[tuple[Path, Path]]:
    moves = []
    for target, names in MOVES.items():
        for name in names:
            source = ROOT / name
            if source.exists():
                moves.append((source, ROOT / target / Path(name).name))
    return moves


def commit(message: str) -> None:
    git("add", "-A")
    if git("diff", "--cached", "--quiet", check=False).returncode == 0:
        print(f"  (brak zmian do zapisania: {message})")
        return
    git("commit", "-q", "-m", message)
    print(f"  commit: {message}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--wykonaj", action="store_true", help="Naprawdę wykonaj.")
    parser.add_argument("--bez-gita", action="store_true", help="Pomiń git.")
    args = parser.parse_args(argv)

    moves = plan()
    conflicts = [(s, t) for s, t in moves if t.exists()]
    use_git = not args.bez_gita

    print(f"Projekt: {ROOT}")
    if use_git:
        if not has_git():
            print("Nie znaleziono gita. Zainstaluj Git for Windows albo uruchom z --bez-gita.")
            return 1
        repo = (ROOT / ".git").exists()
        print("Git: " + ("repozytorium już jest" if repo else "założę repozytorium") +
              ", .gitignore, commit przed i po porządkach")
    print(f"Do przeniesienia: {len(moves)}")
    for source, target in moves:
        print(f"  {source.relative_to(ROOT)}  ->  {target.relative_to(ROOT)}")
    if conflicts:
        print("Cel już istnieje (nic nie robię):")
        for source, target in conflicts:
            print(f"  {target.relative_to(ROOT)}")
        return 1
    if not args.wykonaj:
        print("\nTo był podgląd. Żeby wykonać: tools\\porzadki.py --wykonaj")
        return 0

    if use_git:
        if not (ROOT / ".git").exists():
            git("init", "-q")
            print("  git init")
        if git("config", "user.name", check=False).returncode != 0:
            git("config", "user.name", "farmLastZ")
            git("config", "user.email", "farm@localhost")
        gitignore = ROOT / ".gitignore"
        if not gitignore.exists():
            gitignore.write_text(GITIGNORE, encoding="utf-8")
            print("  .gitignore")
        commit("Stan przed porządkami")

    for source, target in moves:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(target))
    readme = ROOT / "badania" / "README.md"
    if moves and not readme.exists():
        readme.write_text(README_BADANIA, encoding="utf-8")
    print(f"  przeniesiono: {len(moves)}")

    if use_git:
        commit("Porządki: eksperymenty do badania\\")
        print("\nCofnięcie całości: git reset --hard HEAD~1 "
              "(pliki z .gitignore przenieś z powrotem ręcznie)")
    print("Gotowe.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
