"""Recognise item slots on a Last Z backpack / reward screenshot.

Finds the coloured item slots, compares each with every exported item icon
(``yolo/assets/items``, from tools/extract_game_sprites.py) and prints the
best match with its item name from ``yolo/assets/manifest.csv``.  Writes a
CSV and a picture with the results drawn on it next to the screenshot.

Usage (from D:\\projekty\\farmLastZ)::

    venv\\Scripts\\python.exe -m pip install opencv-python numpy
    venv\\Scripts\\python.exe tools\\read_backpack.py yolo\\backgrounds\\zrzut.png
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

import cv2
import numpy as np

PROJECT = Path(__file__).resolve().parents[1]
ASSETS = PROJECT / "yolo" / "assets"
# Background and placeholder sprites that look like "any slot".
EXCLUDE = {"item_bg", "item_bg_num", "item_skin_vip19_waiting"}


def find_slots(image: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Square, saturated tiles (the item slots) as x, y, w, h, row by row."""

    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    # slots are coloured; the panel around them is pale grey/beige
    mask = ((hsv[..., 1] > 70) & (hsv[..., 2] > 50)).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    boxes = [cv2.boundingRect(c) for c in contours]
    sides = sorted(max(w, h) for x, y, w, h in boxes if w > 30 and h > 30)
    if not sides:
        return []
    typical = sides[len(sides) // 2]
    slots = [(x, y, w, h) for x, y, w, h in boxes
             if 0.8 * typical < w < 1.2 * typical and 0.8 * typical < h < 1.2 * typical]
    slots.sort(key=lambda b: (round(b[1] / (typical * 0.5)), b[0]))
    return slots


def load_icons(size: int) -> list[tuple[str, np.ndarray, np.ndarray]]:
    """Every item icon as (sprite name, BGR, alpha mask) fitted into `size`."""

    icons = []
    for path in sorted((ASSETS / "items").rglob("*.png")):
        if path.stem.lower() in EXCLUDE:
            continue
        rgba = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        if rgba is None or rgba.ndim != 3 or rgba.shape[2] != 4:
            continue
        h, w = rgba.shape[:2]
        scale = size / max(h, w)
        rgba = cv2.resize(rgba, (max(1, int(w * scale)), max(1, int(h * scale))),
                          interpolation=cv2.INTER_AREA)
        icons.append((path.stem, rgba[..., :3], rgba[..., 3]))
    return icons


def item_names() -> dict[str, str]:
    names = {}
    manifest = ASSETS / "manifest.csv"
    if manifest.is_file():
        with manifest.open(encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle, delimiter=";"):
                if row["group"] == "items":
                    first = (row["item_names"] or "").split("|")[0]
                    names[row["sprite"]] = first
    return names


def best_match(tile: np.ndarray, icons_by_scale) -> tuple[str, float]:
    best = ("", -1.0)
    for icons in icons_by_scale:
        for name, bgr, alpha in icons:
            if bgr.shape[0] > tile.shape[0] or bgr.shape[1] > tile.shape[1]:
                continue
            mask = cv2.merge([(alpha > 128).astype(np.uint8) * 255] * 3)
            if mask.max() == 0:
                continue
            score = cv2.matchTemplate(tile, bgr, cv2.TM_CCOEFF_NORMED, mask=mask).max()
            if np.isfinite(score) and score > best[1]:
                best = (name, float(score))
    return best


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("screenshot", type=Path)
    args = parser.parse_args(argv)

    image = cv2.imread(str(args.screenshot))
    if image is None:
        print(f"Cannot read {args.screenshot}")
        return 1
    slots = find_slots(image)
    if not slots:
        print("No item slots found.")
        return 1
    side = int(np.median([max(w, h) for _, _, w, h in slots]))
    # icons fill roughly 70-95 % of a slot
    icons_by_scale = [load_icons(int(side * f)) for f in (0.72, 0.82, 0.92)]
    names = item_names()

    rows, canvas = [], image.copy()
    for number, (x, y, w, h) in enumerate(slots, 1):
        tile = image[y:y + h, x:x + w]
        sprite, score = best_match(tile, icons_by_scale)
        name = names.get(sprite, "")
        rows.append([number, x, y, w, h, sprite, name, f"{score:.3f}"])
        colour = (0, 200, 0) if score >= 0.85 else (0, 165, 255)
        cv2.rectangle(canvas, (x, y), (x + w, y + h), colour, 2)
        cv2.putText(canvas, str(number), (x + 3, y + 16), cv2.FONT_HERSHEY_SIMPLEX,
                    0.5, colour, 2)
        print(f"{number:>3}  {score:.3f}  {sprite:<40} {name}")

    out_csv = args.screenshot.with_suffix(".items.csv")
    with out_csv.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle, delimiter=";")
        writer.writerow(["slot", "x", "y", "w", "h", "sprite", "item", "score"])
        writer.writerows(rows)
    cv2.imwrite(str(args.screenshot.with_suffix(".items.png")), canvas)
    print(f"{len(rows)} slots -> {out_csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
