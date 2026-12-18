"""Export Last Z sprites (item icons, UI, world map icons) as PNG files.

Reads the game's AssetBundles read-only, cuts every sprite out of its atlas
and writes it to ``yolo/assets/<group>/<folder>/<sprite>.png`` together with
``yolo/assets/manifest.csv``.  Item icons are linked to item ids and names
from ``badania/dane/resource_test_copy/static_item_catalog.json`` (or the old
``resource_test_copy/`` place) when it exists.

Usage (from D:\\projekty\\farmLastZ)::

    venv\\Scripts\\python.exe -m pip install UnityPy Pillow
    venv\\Scripts\\python.exe tools\\extract_game_sprites.py
    venv\\Scripts\\python.exe tools\\extract_game_sprites.py --groups items ui
    venv\\Scripts\\python.exe tools\\extract_game_sprites.py --include "UIAlliance|UIHeroList"

Groups:
    items  every Assets/Main/Sprites/ItemIcons* atlas (rewards, backpack)
    ui     common buttons, main screen, build buttons, troops, mail, alliance
    world  world-map icons (LodIcon, UIWorldPoint, TankWorld2d, city icons)
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
SANDBOX = Path(r"C:\Sandbox\doktorb\PEva")
# Bundle folders inside the sandbox: hot updates first, then the install.
BUNDLE_DIRS = (
    "user/current/AppData/LocalLow/ReadyGo/LastZ/AssetBundles",
    "drive/D/AppData/PEva/Game/Survival_Data/StreamingAssets/AssetBundles",
)

# group -> (bundle file name pattern, asset path pattern)
GROUPS = {
    "items": (
        r"^main_(atlas|sprites)_itemicons",
        r"^Assets/Main/Sprites/ItemIcons[^/]*/",
    ),
    "ui": (
        r"^main_atlas_(ui_common|uimain3|ui_uimain2_0|ui_uibuildbtns|ui_uitroopsnew"
        r"|uislg_uimail|uislg_common|ui_uialliance|ui_uiherolist)",
        r"^Assets/Main/Sprites/(UI/(Common|UIMain3|UIMain2\.0|UIBuildBtns|UITroopsNew"
        r"|UIAlliance|UIHeroList)|Slg/UI/(UIMail|Common))(/|$)",
    ),
    "world": (
        r"^main_(atlas_lodicon|sprites_lodicon|uitexture_uiworldpoint"
        r"|sprites_tankworld2d|uitexture_buildiconoutcity)",
        r"^Assets/Main/(Sprites/(LodIcon|TankWorld2d)|UITexture/(UIWorldPoint"
        r"|BuildIconOutCity))/",
    ),
}
SAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def bundle_files(sandbox: Path, name_pattern: re.Pattern) -> list[Path]:
    """Newest copy of each matching bundle (hot update beats the install)."""

    chosen: dict[str, Path] = {}
    for sub in BUNDLE_DIRS:
        folder = sandbox / sub
        if not folder.is_dir():
            continue
        for path in folder.glob("*.bundle"):
            if not name_pattern.search(path.name):
                continue
            base = re.sub(r"_[0-9a-f]{32}\.bundle$", "", path.name)
            if base not in chosen or path.stat().st_mtime > chosen[base].stat().st_mtime:
                chosen[base] = path
    return sorted(chosen.values())


def load_bundle(path: Path):
    import UnityPy

    data = path.read_bytes()
    if data.startswith(b"UnityRaw") and data[8:15] == b"UnityFS":
        data = data[8:]  # the game's own prefix; the file is not changed
    return UnityPy.load(data)


def item_index(catalog: Path) -> dict[str, list[tuple[str, str]]]:
    """Icon name -> [(item id, item name)] from the static item catalog."""

    if not catalog.is_file():
        return {}
    items = json.loads(catalog.read_text(encoding="utf-8"))
    items = items if isinstance(items, list) else list(items.values())
    index: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for item in items:
        icon = str(item.get("icon") or "").split("/")[-1].lower()
        if icon:
            index[icon].append((str(item.get("id")), str(item.get("name") or "")))
    return index


def export(sandbox: Path, out: Path, groups: list[str], include: str | None,
           catalog: Path) -> int:
    icons = item_index(catalog)
    rows: list[list] = []
    seen: set[str] = set()
    for group in groups:
        name_re, path_re = (re.compile(p, re.I) for p in GROUPS[group])
        files = bundle_files(sandbox, name_re)
        print(f"[{group}] {len(files)} bundles")
        for path in files:
            try:
                env = load_bundle(path)
            except Exception as error:
                print(f"  skip {path.name}: {type(error).__name__}: {error}")
                continue
            for asset_path, obj in env.container.items():
                if not path_re.search(asset_path):
                    continue
                if include and not re.search(include, asset_path, re.I):
                    continue
                if obj.type.name not in ("Sprite", "Texture2D"):
                    continue
                key = f"{group}:{asset_path}"
                if key in seen:
                    continue
                seen.add(key)
                try:
                    image = obj.read().image
                except Exception as error:
                    print(f"  {asset_path}: {type(error).__name__}")
                    continue
                parts = asset_path.split("/")
                # two levels keep Sprites/UI/Common/New and Slg/UI/Common/New apart
                folder = "_".join(parts[-3:-1]) if parts[-2] in ("New", "Common") else parts[-2]
                name = Path(asset_path).stem
                target = out / group / SAFE.sub("_", folder) / f"{SAFE.sub('_', name)}.png"
                target.parent.mkdir(parents=True, exist_ok=True)
                image.save(target)
                matches = icons.get(name.lower(), [])
                rows.append([
                    group, folder, name, target.relative_to(out).as_posix(),
                    image.width, image.height,
                    "|".join(i for i, _ in matches), "|".join(n for _, n in matches),
                    path.name,
                ])
    out.mkdir(parents=True, exist_ok=True)
    with (out / "manifest.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle, delimiter=";")
        writer.writerow(["group", "folder", "sprite", "file", "width", "height",
                         "item_ids", "item_names", "bundle"])
        writer.writerows(sorted(rows))
    linked = sum(1 for r in rows if r[6])
    print(f"{len(rows)} PNG -> {out}  ({linked} linked to item ids)")
    return 0 if rows else 1


def default_catalog() -> Path:
    """The item catalog in badania\\dane (after the tidy-up) or its old place."""

    for place in ("badania/dane/resource_test_copy", "resource_test_copy"):
        path = PROJECT / place / "static_item_catalog.json"
        if path.is_file():
            return path
    return PROJECT / "badania/dane/resource_test_copy/static_item_catalog.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sandbox-root", type=Path, default=SANDBOX)
    parser.add_argument("--out", type=Path, default=PROJECT / "yolo" / "assets")
    parser.add_argument("--groups", nargs="+", choices=sorted(GROUPS),
                        default=sorted(GROUPS))
    parser.add_argument("--include", help="Extra regex the asset path must match.")
    parser.add_argument("--catalog", type=Path, default=default_catalog())
    args = parser.parse_args(argv)
    return export(args.sandbox_root, args.out, args.groups, args.include, args.catalog)


if __name__ == "__main__":
    sys.exit(main())
