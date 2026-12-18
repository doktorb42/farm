"""Build a synthetic YOLO dataset from exported game sprites.

Pastes the sprites listed in ``yolo/classes.txt`` onto background images
(your own game screenshots in ``yolo/backgrounds``), at random sizes and
positions, optionally on a reward-slot frame with an "x10"-style count, and
writes images + YOLO labels + ``data.yaml``.  Use it to get a first model;
then add real screenshots labelled by hand for a reliable one.

classes.txt, one class per line (``#`` starts a comment)::

    zent       = items/ItemIcons/Common_icon_money.png
    food       = items/ItemIcons/UI_Icon_shiwu.png
    btn_close  = ui/UI_Common/common_btn_close.png ; noframe

``; noframe`` pastes the sprite as it is (buttons, map icons) instead of on
a reward-slot frame.

Usage (from D:\\projekty\\farmLastZ)::

    venv\\Scripts\\python.exe tools\\make_synthetic_yolo.py --count 2000
"""
from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageEnhance

PROJECT = Path(__file__).resolve().parents[1]
YOLO = PROJECT / "yolo"
# Reward-slot frame colours seen in the game (green, blue, purple, orange).
FRAMES = [(64, 128, 58), (47, 95, 160), (112, 64, 168), (186, 128, 40)]


def read_classes(path: Path) -> list[tuple[str, Path, bool]]:
    classes = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or "=" not in line:
            continue
        name, _, rest = line.partition("=")
        file_part, _, flags = rest.partition(";")
        classes.append((name.strip(), YOLO / "assets" / file_part.strip(),
                        "noframe" in flags))
    return classes


def backgrounds(folder: Path, size: tuple[int, int]) -> list[Image.Image]:
    images = [Image.open(p).convert("RGB") for p in sorted(folder.glob("*"))
              if p.suffix.lower() in (".png", ".jpg", ".jpeg")]
    if images:
        return images
    print(f"No screenshots in {folder}; using plain panels (add real ones!)")
    return [Image.new("RGB", size, color) for color in
            [(222, 216, 204), (205, 196, 180), (60, 52, 44), (238, 228, 210)]]


def slot(sprite: Image.Image, size: int, rng: random.Random, font) -> Image.Image:
    """The sprite on a coloured reward slot with a count, like the mail UI."""

    tile = Image.new("RGBA", (size, size), FRAMES[rng.randrange(len(FRAMES))] + (255,))
    draw = ImageDraw.Draw(tile)
    draw.rectangle([0, 0, size - 1, size - 1], outline=(30, 30, 30, 255), width=2)
    icon = sprite.copy()
    icon.thumbnail((int(size * 0.85), int(size * 0.85)))
    tile.alpha_composite(icon, ((size - icon.width) // 2, (size - icon.height) // 2))
    if rng.random() < 0.8:
        text = rng.choice(["1", "2", "3", "5", "10", "20", "25", "50", "1.0K", "2.7M"])
        x, y = size - 4 - draw.textlength(text, font=font), size - font.size - 6
        draw.text((x, y), text, font=font, fill="white", stroke_width=2,
                  stroke_fill="black")
    return tile


def generate(count: int, out: Path, image_size: int, seed: int, val_share: float) -> int:
    classes = read_classes(YOLO / "classes.txt")
    if not classes:
        print("yolo/classes.txt has no classes")
        return 1
    sprites = []
    for name, path, noframe in classes:
        if not path.is_file():
            print(f"missing sprite for '{name}': {path}")
            return 1
        sprites.append((Image.open(path).convert("RGBA"), noframe))
    rng = random.Random(seed)
    bgs = backgrounds(YOLO / "backgrounds", (image_size, image_size))
    try:
        font = ImageFont.truetype("arialbd.ttf", 16)
    except OSError:
        font = ImageFont.load_default()

    for split in ("train", "val"):
        (out / "images" / split).mkdir(parents=True, exist_ok=True)
        (out / "labels" / split).mkdir(parents=True, exist_ok=True)

    for index in range(count):
        split = "val" if rng.random() < val_share else "train"
        bg = rng.choice(bgs)
        # random crop of the screenshot, so icons land on real game scenery
        side = min(bg.width, bg.height, rng.randint(image_size // 2, image_size * 2))
        x0, y0 = rng.randint(0, bg.width - side), rng.randint(0, bg.height - side)
        canvas = bg.crop((x0, y0, x0 + side, y0 + side)).resize((image_size, image_size))
        canvas = ImageEnhance.Brightness(canvas).enhance(rng.uniform(0.8, 1.15)).convert("RGBA")
        labels, boxes = [], []
        for _ in range(rng.randint(1, 8)):
            cls = rng.randrange(len(sprites))
            sprite, noframe = sprites[cls]
            size = rng.randint(int(image_size * 0.06), int(image_size * 0.18))
            if noframe:
                obj = sprite.copy()
                obj.thumbnail((size, size))
            else:
                obj = slot(sprite, size, rng, font)
            if obj.width < 4 or obj.height < 4:
                continue
            x = rng.randint(0, image_size - obj.width)
            y = rng.randint(0, image_size - obj.height)
            box = (x, y, x + obj.width, y + obj.height)
            if any(not (box[2] <= b[0] or box[0] >= b[2] or box[3] <= b[1] or box[1] >= b[3])
                   for b in boxes):
                continue  # no overlapping objects
            canvas.alpha_composite(obj, (x, y))
            boxes.append(box)
            labels.append(f"{cls} {(x + obj.width / 2) / image_size:.6f} "
                          f"{(y + obj.height / 2) / image_size:.6f} "
                          f"{obj.width / image_size:.6f} {obj.height / image_size:.6f}")
        stem = f"syn_{index:06d}"
        canvas.convert("RGB").save(out / "images" / split / f"{stem}.jpg", quality=90)
        (out / "labels" / split / f"{stem}.txt").write_text("\n".join(labels) + "\n")

    names = "\n".join(f"  {i}: {name}" for i, (name, _, _) in enumerate(classes))
    (out / "data.yaml").write_text(
        f"path: {out.as_posix()}\ntrain: images/train\nval: images/val\nnames:\n{names}\n",
        encoding="utf-8",
    )
    print(f"{count} images, {len(classes)} classes -> {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--count", type=int, default=1000)
    parser.add_argument("--out", type=Path, default=YOLO / "dataset_synthetic")
    parser.add_argument("--size", type=int, default=640)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--val", type=float, default=0.15, help="Share of validation images.")
    args = parser.parse_args(argv)
    return generate(args.count, args.out, args.size, args.seed, args.val)


if __name__ == "__main__":
    sys.exit(main())
