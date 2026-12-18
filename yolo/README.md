# YOLO dataset for Last Z

## 1. Export the game graphics (once, and after game updates)

```cmd
venv\Scripts\python.exe -m pip install UnityPy Pillow
venv\Scripts\python.exe tools\extract_game_sprites.py
```

Reads the game's bundles in the Sandbox read-only and writes PNG files to
`yolo\assets\`:

| Folder | What | Use for |
|---|---|---|
| `items\` | item icons (rewards, backpack, trucks) | items in rewards / backpack |
| `ui\` | buttons, main screen, mail, troops, alliance | buttons and windows |
| `world\` | world-map icons (zoomed-out map, map points, city icons) | map elements |

`yolo\assets\manifest.csv` lists every PNG with its size and, for item icons,
the item ids and names it belongs to (one icon can serve several items, e.g.
all Electricity packs share `Common_icon_electricity`).

Only some groups: `--groups items ui`.  Extra filter: `--include "UIAlliance"`.

## 2. Choose the classes

Edit `yolo\classes.txt`: one line per thing the model must find,
`name = file from yolo\assets ; noframe`.  Use `noframe` for buttons and map
icons; item icons are drawn on a reward slot with a count ("x10", "2.7M").
Pick only what the bot needs - 10-40 classes train much better than 1000.

## 3. Backgrounds

Put real game screenshots (PNG/JPG, any size) in `yolo\backgrounds\`.
Important: a background must NOT show unlabelled copies of your classes
(e.g. a Zent icon when `zent` is a class) - the model would learn that the
object is background.  Use screens where those objects are absent.

## 4. Generate synthetic training data

```cmd
venv\Scripts\python.exe tools\make_synthetic_yolo.py --count 3000
```

Writes `yolo\dataset_synthetic\` (images, labels, `data.yaml`).

## 5. Train

```cmd
venv\Scripts\python.exe -m pip install ultralytics
venv\Scripts\yolo.exe detect train data=yolo\dataset_synthetic\data.yaml model=yolov8n.pt imgsz=640 epochs=100
```

## 6. Make it reliable: real screenshots

Synthetic data gets a first model.  For one that works in the game, label
100-300 real screenshots (e.g. with Label Studio or CVAT, YOLO format) and
train on both.  World-map objects drawn in 3D (trucks, Boomers, resource
tiles, bases) are not in these PNGs at all - they need real screenshots.
