"""YOLO step 2: label REAL game screenshots by themselves, with the game's own sprites.

For every screenshot the bot saved (diagnostics\\routine_*, stuck_*, record_*\\step_*.png)
each class sprite of yolo\\classes.txt is looked for at several sizes (masked template
matching on the sprite's alpha). Strong matches become YOLO labels:

  yolo\\dataset_real\\images\\{train,val}\\*.jpg + labels\\...\\*.txt + data.yaml
  yolo\\dataset_real\\_preview\\*.jpg   the boxes drawn, to look through by eye
  yolo\\dataset_real\\_summary.txt      matches per class

A real screenshot with real labels teaches more than any synthetic picture; the preview
is for checking the matcher did not invent things. Then train on dataset_real (and
dataset_synthetic, if wanted):

  venv\\Scripts\\python.exe tools\\yolo_autolabel.py
  venv\\Scripts\\yolo.exe detect train data=yolo\\dataset_real\\data.yaml model=yolov8n.pt imgsz=960 epochs=80
"""

from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

import cv2
import numpy as np

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "tools"))
from make_synthetic_yolo import read_classes  # noqa: E402

YOLO = PROJECT / "yolo"
DIAG = PROJECT / "diagnostics"
# the game draws its UI at about a third .. three quarters of the sprite size (1280x720)
SCALES = [round(0.25 + 0.05 * i, 2) for i in range(12)]          # 0.25 .. 0.80
THRESH = 0.88                                                    # masked CCOEFF: strong only
REAL_THRESH = 0.90                                               # real crops: near-identical
COLORS = [(66, 135, 245), (245, 66, 66), (66, 245, 135), (245, 200, 66), (200, 66, 245),
          (66, 245, 245), (245, 66, 200), (150, 150, 150)]


def sprite(path: Path):
    im = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if im is None:
        return None
    if im.shape[2] == 3:
        im = np.dstack([im, np.full(im.shape[:2], 255, np.uint8)])
    return im


def real_template(path: Path):
    """A crop of a real frame, marked "real": matched at 1:1 on its centre (badges such as
    the red "5" in a corner change, the icon does not)."""
    im = cv2.imread(str(path), cv2.IMREAD_COLOR)
    return None if im is None else ("real", im)


def find_real(img: np.ndarray, t: np.ndarray) -> list[tuple[int, int, int, int, float]]:
    h, w = t.shape[:2]
    my, mx = int(h * 0.2), int(w * 0.2)
    c = np.ascontiguousarray(t[my:h - my, mx:w - mx]) if h >= 20 and w >= 20 else t
    if c is t:
        my = mx = 0
    res = cv2.matchTemplate(img, c, cv2.TM_CCOEFF_NORMED)
    ys, xs = np.where(res >= REAL_THRESH)
    hits = sorted(((int(x) - mx, int(y) - my, int(x) - mx + w, int(y) - my + h, float(res[y, x]))
                   for y, x in zip(ys, xs)), key=lambda b: -b[4])
    keep = []
    for b in hits:
        if all(iou(b, k) < 0.3 for k in keep):
            keep.append(b)
        if len(keep) >= 12:
            break
    return keep


def core(t: np.ndarray):
    """The largest centred box of the sprite that is fully opaque: matched without a mask
    (FFT, ~100x faster than masked matching). None when that box is too small."""
    a = t[:, :, 3] > 200
    h, w = a.shape
    for f in (0.0, 0.1, 0.15, 0.2, 0.25, 0.3):
        y1, y2, x1, x2 = int(h * f), h - int(h * f), int(w * f), w - int(w * f)
        if y2 - y1 >= 8 and x2 - x1 >= 8 and a[y1:y2, x1:x2].all():
            return x1, y1, x2, y2
    return None


def find(img: np.ndarray, spr: np.ndarray) -> list[tuple[int, int, int, int, float]]:
    """(x1, y1, x2, y2, score) of the sprite in img, all sizes, after NMS."""
    hits = []
    for s in SCALES:
        w, h = int(spr.shape[1] * s), int(spr.shape[0] * s)
        if w < 10 or h < 10 or w >= img.shape[1] or h >= img.shape[0]:
            continue
        t = cv2.resize(spr, (w, h), interpolation=cv2.INTER_AREA)
        c = core(t)
        if c is not None:                            # opaque inner box: fast, no mask
            cx1, cy1, cx2, cy2 = c
            res = cv2.matchTemplate(img, np.ascontiguousarray(t[cy1:cy2, cx1:cx2, :3]), cv2.TM_CCOEFF_NORMED)
        else:
            mask = (t[:, :, 3] > 128).astype(np.uint8) * 255
            if mask.mean() < 25:
                continue
            cx1 = cy1 = 0
            res = cv2.matchTemplate(img, np.ascontiguousarray(t[:, :, :3]), cv2.TM_CCOEFF_NORMED,
                                    mask=cv2.merge([mask, mask, mask]))
        res = np.nan_to_num(res, nan=0.0, posinf=0.0, neginf=0.0)
        ys, xs = np.where(res >= THRESH)
        for y, x in zip(ys, xs):
            x0, y0 = int(x) - cx1, int(y) - cy1           # back to the whole sprite's box
            hits.append((x0, y0, x0 + w, y0 + h, float(res[y, x])))
    hits.sort(key=lambda b: -b[4])
    keep = []
    for b in hits:                                   # non-maximum suppression, IoU 0.3
        if all(iou(b, k) < 0.3 for k in keep):
            keep.append(b)
        if len(keep) >= 12:
            break
    return keep


def iou(a, b) -> float:
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    return inter / float((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter or 1)


def shots(limit: int) -> list[Path]:
    files = sorted(DIAG.glob("routine_*.png")) + sorted(DIAG.glob("stuck_*.png")) + \
        sorted(DIAG.glob("record_*/step_*.png")) + sorted(DIAG.glob("record_*/final.png")) + \
        sorted((YOLO / "backgrounds").glob("*.png"))
    return files[-limit:] if limit else files


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=YOLO / "dataset_real")
    ap.add_argument("--limit", type=int, default=0, help="only the last N screenshots (0 = all)")
    ap.add_argument("--val", type=float, default=0.15)
    args = ap.parse_args()
    real = sorted((YOLO / "templates_real").glob("*.png"))
    if real:            # crops of real 1280x720 frames: pixel-identical UI, one scale, fast
        sprites = [(p.stem, real_template(p)) for p in real]
    else:
        sprites = [(name, sprite(p)) for name, p, _ in read_classes(YOLO / "classes.txt")]
    for name, s in sprites:
        if s is None:
            print("brak grafiki klasy", name)
            return 1
    for sub in ("images/train", "images/val", "labels/train", "labels/val", "_preview"):
        (args.out / sub).mkdir(parents=True, exist_ok=True)
    rng = random.Random(0)
    counts = {name: 0 for name, _ in sprites}
    files = shots(args.limit)
    print(f"{len(files)} zrzutów, {len(sprites)} klas")
    labelled = 0
    for n, f in enumerate(files, 1):
        img = cv2.imread(str(f), cv2.IMREAD_COLOR)
        if img is None or img.shape[1] < 600:
            continue
        if img.shape[:2] != (720, 1280):                  # the bot's frame size: templates fit 1:1
            img = cv2.resize(img, (1280, 720), interpolation=cv2.INTER_AREA)
        lines, prev = [], img.copy()
        H, W = img.shape[:2]
        for ci, (name, spr) in enumerate(sprites):
            found = find_real(img, spr[1]) if isinstance(spr, tuple) else find(img, spr)
            for x1, y1, x2, y2, sc in found:
                lines.append(f"{ci} {(x1 + x2) / 2 / W:.6f} {(y1 + y2) / 2 / H:.6f} {(x2 - x1) / W:.6f} {(y2 - y1) / H:.6f}")
                counts[name] += 1
                c = COLORS[ci % len(COLORS)]
                cv2.rectangle(prev, (x1, y1), (x2, y2), c, 2)
                cv2.putText(prev, f"{name} {sc:.2f}", (x1, max(10, y1 - 3)), cv2.FONT_HERSHEY_SIMPLEX, 0.4, c, 1)
        split = "val" if rng.random() < args.val else "train"
        stem = f.parent.name + "_" + f.stem if f.parent != DIAG else f.stem
        cv2.imwrite(str(args.out / "images" / split / f"{stem}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
        (args.out / "labels" / split / f"{stem}.txt").write_text("\n".join(lines) + ("\n" if lines else ""))
        if lines:
            labelled += 1
            cv2.imwrite(str(args.out / "_preview" / f"{stem}.jpg"), prev, [cv2.IMWRITE_JPEG_QUALITY, 80])
        if n % 25 == 0:
            print(f"  {n}/{len(files)}")
    names = "\n".join(f"  {i}: {name}" for i, (name, _) in enumerate(sprites))
    (args.out / "data.yaml").write_text(f"path: {args.out.as_posix()}\ntrain: images/train\nval: images/val\nnames:\n{names}\n",
                                        encoding="utf-8")
    summary = [f"{len(files)} zrzutów, {labelled} z co najmniej jedną etykietą"] + \
        [f"{v:5d}  {k}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])]
    (args.out / "_summary.txt").write_text("\n".join(summary) + "\n", encoding="utf-8")
    print("\n".join(summary))
    print("podgląd:", args.out / "_preview")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
