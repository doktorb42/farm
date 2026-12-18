"""English game texts (dialog id -> text) from the Last Z localization bundle.

Mail titles and bodies in the database are stored only as text ids such as
``311111``.  The game ships every text in
``Survival_Data/StreamingAssets/AssetBundles/datatable_lang_localization_*.bundle``
as plain ``id=text`` lines.  This module reads that bundle (read-only) and
keeps the English table in ``scan/game_texts_en.json`` so later scans do not
need the bundle or UnityPy.

Refresh after a game update::

    venv\\Scripts\\python.exe -m pip install UnityPy
    venv\\Scripts\\python.exe -m scan.game_texts --sandbox-root C:\\Sandbox\\doktorb\\PEva
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

CACHE = Path(__file__).with_name("game_texts_en.json")
BUNDLE_PATTERN = "datatable_lang_localization_*.bundle"
ENGLISH_MARKER = "100001=Survivor EXP"
# Sandbox sub-folders that may hold the bundle (game install, hot updates).
SEARCH_DIRS = ("drive", "user")

ITEMS_CACHE = Path(__file__).with_name("game_items_en.json")

_loaded: dict[str, str] | None = None
_items: dict[str, str] | None = None


def build_items(goods_json: Path, texts: dict[str, str]) -> dict[str, str]:
    """Item id -> English name from a dumped ``goods`` table.

    ``goods_json`` is the ``{"index": ..., "data": ...}`` dump of the game's
    goods table (``badania/dane/resource_test_copy/goods_runtime.json``).  A row's name is
    either a text id ("name") or a template with its value ("name_value",
    e.g. {"182050": "50"} -> "50 Diamonds").
    """

    table = json.loads(Path(goods_json).read_text(encoding="utf-8"))
    column = {name: str(info["1"]) for name, info in table["index"].items()}
    items: dict[str, str] = {}
    for row in table["data"].values():
        item_id = str(row.get(column["id"]))
        name = texts.get(str(row.get(column["name"]) or ""), "")
        values = row.get(column.get("name_value", ""), {})
        if not name and isinstance(values, dict) and values:
            text_id, value = next(iter(values.items()))
            name = texts.get(str(text_id), "").replace("{0}", str(value))
        if str(row.get(column.get("type", ""))) == "93":  # hero fragment
            hero = str(row.get(column.get("para2", ""), "") or "")
            if "{0}" in name:
                name = name.replace("{0}", f"Hero {hero}" if hero else "Hero")
            elif name and not name.endswith("Fragment"):
                name = f"{name} Fragment"
        if "{0}" in name:
            name = name.replace("{0}", "?")
        if name:
            items[item_id] = name
    return items


def items(refresh_from: Path | None = None) -> dict[str, str]:
    """Item names from ``game_items_en.json`` (built once from the dump)."""

    global _items
    if _items is not None and refresh_from is None:
        return _items
    table: dict[str, str] = {}
    if refresh_from is not None:
        table = build_items(refresh_from, load())
        ITEMS_CACHE.write_text(json.dumps(table, ensure_ascii=False, indent=0),
                               encoding="utf-8")
    elif ITEMS_CACHE.is_file():
        table = json.loads(ITEMS_CACHE.read_text(encoding="utf-8"))
    _items = table
    return table


def find_bundle(sandbox_root: Path) -> Path | None:
    """Newest localization bundle anywhere in the sandbox's game folders."""

    found: list[Path] = []
    for sub in SEARCH_DIRS:
        base = Path(sandbox_root) / sub
        if base.is_dir():
            found.extend(base.rglob(BUNDLE_PATTERN))
    if not found:
        return None
    return max(found, key=lambda path: path.stat().st_mtime)


def extract(bundle: Path) -> dict[str, str]:
    """Read the English text table out of the localization bundle."""

    import UnityPy  # optional dependency, only needed for a refresh

    data = Path(bundle).read_bytes()
    # The game prefixes its bundles with 8 bytes ("UnityRaw") before UnityFS.
    if data.startswith(b"UnityRaw") and data[8:15] == b"UnityFS":
        data = data[8:]
    env = UnityPy.load(data)
    for obj in env.objects:
        if obj.type.name != "TextAsset":
            continue
        script = obj.read().m_Script
        text = (
            script if isinstance(script, str)
            else bytes(script).decode("utf-8", "replace")
        )
        if ENGLISH_MARKER not in text[:200]:
            continue
        table: dict[str, str] = {}
        for line in text.splitlines():
            key, sep, value = line.partition("=")
            if sep:
                table[key.strip()] = value.replace("\\n", "\n")
        return table
    raise ValueError(f"No English text table in {bundle}")


def load(sandbox_root: Path | None = None, refresh: bool = False) -> dict[str, str]:
    """English texts from the cache, extracting them first when needed."""

    global _loaded
    if _loaded is not None and not refresh:
        return _loaded
    table: dict[str, str] = {}
    if CACHE.is_file() and not refresh:
        table = json.loads(CACHE.read_text(encoding="utf-8"))
    elif sandbox_root is not None:
        bundle = find_bundle(Path(sandbox_root))
        if bundle is not None:
            try:
                table = extract(bundle)
                CACHE.write_text(
                    json.dumps(table, ensure_ascii=False), encoding="utf-8"
                )
            except Exception as error:  # keep scanning without texts
                print(f"Game texts not loaded ({type(error).__name__}: {error})")
    _loaded = table
    return table


def text(text_id: Any, default: str = "") -> str:
    return (_loaded or {}).get(str(text_id), default)


def render(content: Any, texts: dict[str, str] | None = None) -> str:
    """Fill a mail ``{"dialog": {"id": ..., "params": [...]}}`` with values."""

    texts = texts if texts is not None else (_loaded or {})
    if not isinstance(content, dict):
        return ""
    if isinstance(content.get("text"), str):
        return content["text"]
    dialog = content.get("dialog")
    if not isinstance(dialog, dict):
        return ""
    template = texts.get(str(dialog.get("id")), "")
    if not template:
        return f"[tekst gry {dialog.get('id')}]"
    values = [_param(p, texts) for p in dialog.get("params") or []]
    for index, value in enumerate(values):
        template = template.replace("{" + str(index) + "}", value)
    return template


def _param(param: Any, texts: dict[str, str]) -> str:
    if not isinstance(param, dict):
        return str(param)
    if "user" in param and isinstance(param["user"], dict):
        user = param["user"]
        abbr = f"[{user.get('abbr')}]" if user.get("abbr") else ""
        return f"{abbr}{user.get('name', '')}"
    if "point" in param and isinstance(param["point"], dict):
        p = param["point"]
        return f"State {p.get('server')} X:{p.get('x')} Y:{p.get('y')}"
    if "dialog" in param:
        return render(param, texts)
    if "text" in param:
        return str(param["text"])
    if "integerWithSpearated" in param:
        value = param["integerWithSpearated"].get("value", "")
        try:
            return f"{int(value):,}"
        except (TypeError, ValueError):
            return str(value)
    if "scout" in param:
        target = (param["scout"] or {}).get("target", "")
        return "Headquarters" if target == "BASE" else str(target).title()
    if "monster" in param:
        return f"potwor {param['monster'].get('id')}"
    return ""


def main() -> int:
    parser = argparse.ArgumentParser(description="Refresh scan/game_texts_en.json")
    parser.add_argument("--sandbox-root", type=Path, default=Path(r"C:\Sandbox\doktorb\PEva"))
    parser.add_argument("--bundle", type=Path, help="Use this bundle file directly.")
    parser.add_argument("--goods", type=Path,
                        help="Also rebuild game_items_en.json from a goods table dump "
                             "(badania/dane/resource_test_copy/goods_runtime.json).")
    args = parser.parse_args()
    if args.bundle:
        table = extract(args.bundle)
        CACHE.write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")
    else:
        table = load(args.sandbox_root, refresh=True)
    print(f"{len(table)} texts -> {CACHE}")
    if args.goods:
        names = items(refresh_from=args.goods)
        print(f"{len(names)} item names -> {ITEMS_CACHE}")
    return 0 if table else 1


if __name__ == "__main__":
    raise SystemExit(main())
