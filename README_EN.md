# farmLastZ (English overview)

A Windows bot that plays the daily routine of a **farm account** in *Last Z: Survival Shooter*
(PC client). It looks at the game window (screenshots + OCR), clicks like a person would, and
only moves the mouse when the owner has not touched mouse/keyboard for a while. No language
model, no chat bot: just the game's daily tasks, one after another.

The code and the panel were written in Polish; the panel has an English mode
(Settings → language `en`, translations in `farm/lang_en.py`). Comments in the code are English.

> **Read first.** Automating a game is against most games' terms of service and can get the
> account banned. The owner of this project runs it only on his own farm account and accepts
> that risk. Use it only on accounts you own.

## What it does

| Area | Tasks |
|---|---|
| Daily | free rewards (Idle Reward, Warrior Pass, VIP shop free items), alliance gifts, mail, tech donations (Zent only), helping allies |
| Map | gathering (squads 2/3, picks the resource that is lowest), trucks (own truck; on Wednesday/Saturday refreshes for an S-rank truck), bounty missions |
| Events | Danger Lurks rallies, Furylord, Survival Saga (Sun–Tue), event task rewards |
| Base | healing, training, City Wall repair (diamonds only below 30 %, max 200/day) |
| Defence | 8 h shield only when a *player* attacks (never for scouts or event zombies) |
| Season 2 | reads Season Buildings (Frost Core, Icebloom, production, virus resistance), collects Icebloom, upgrades Bio Lab / Smart Greenhouses by a planner (`farm/season_plan.py`), asks alliance help, uses the free 107-min speed-up, hunts Snow Leopards for Frost Core (`farm/hunt.py`) |

Hard rules built into the code: never attacks players; never targets the NAP alliances listed in
`scan/nap.txt`; never presses "Finish Now", never buys anything, never opens paid offers; diamonds
only for wall repair; only acts on the verified game window inside the named Sandboxie box.

## Requirements

* Windows 10/11, Python **3.12+** (64-bit)
* [Sandboxie-Plus](https://sandboxie-plus.com/) with a box named **PEva** (name is in `config.json`)
* The Last Z PC client (`Survival.exe`) running **inside that box**, window 1280×720
* Optional: `winocr` (Windows OCR) and `rapidocr_onnxruntime` + `onnxruntime-directml` (second OCR on the GPU)

## Step by step: Sandboxie + game + bot

1. **Install Sandboxie-Plus** (default settings).
2. **Create the box**: Sandboxie-Plus → *Sandbox* → *Create New Box* → name `PEva`.
   (Another name works too: put it in `config.json` → `"sandbox_name"`.)
3. **Run the game in the box**: right-click the game launcher → *Run Sandboxed* → choose `PEva`,
   log in to the **farm** account (never your main account).
4. **Window size**: leave the game window at 1280×720 (`config.json` → `fixed_client_size`);
   the bot restores that size by itself 30 s after the game restarts.
5. **Install the bot** (once), in the project folder:
   ```
   python -m venv venv
   venv\Scripts\python.exe -m pip install -r requirements.txt winocr
   ```
6. **Start**:
   ```
   venv\Scripts\python.exe main.py
   ```
   This opens the panel. The big button on top switches the bot on/off. If Sandboxie's
   `SbieDll.dll` is not found automatically, set `"sandboxie_dll_path"` in `config.json`.
7. **Leave the mouse alone**: the bot waits ~20 s after your last mouse/keyboard input, and stops
   immediately when you move the mouse.
8. Logs and screenshots of anything that failed are in `diagnostics/` (created on first run).

Other commands:

| Command | When |
|---|---|
| `venv\Scripts\python.exe main.py --bez-skanu` | bot only, without the mail export helper |
| `venv\Scripts\python.exe main.py --oczy` | only the "eyes" window (preview, calibration) |
| `venv\Scripts\python.exe -m unittest discover -s tests -t .` | tests (≈540; a few need Windows/Tk) |

## Folder map

| Path | What |
|---|---|
| `main.py` | entry point (panel + optional mail export) |
| `farm/` | the panel (`app.py`), day plan, task runner, settings, every farm task (season, hunt, saga, walls, heal, train…) |
| `peva/` | eyes (capture, OCR, screen recognition), hands (clicks, routines, trucks, bounty, events, shield), Sandboxie window discovery |
| `tech/` | the farm's research stats and build-time maths (`time = base / (1 + speed)`) |
| `scan/` | read-only readers for the game's local database copy (mail/battle reports). Needs a local helper that is **not included** |
| `tools/` | utilities (game-update report, YOLO auto-labelling, sprite tools) |
| `tests/` | unit tests with recorded screenshots/words |
| `docs/plan_farmy.md` | the working plan and session diary (Polish) |

## Not included on purpose

Logs, screenshots, recordings (`diagnostics/`), copies of the game database and anything exported
from it (private chats, other players' data), research on game files (`badania/`), extracted game
assets, local settings/state (`farm_settings.json`, `farm_state.json`, `peva_*.json`,
`eye_calibration.json`) and model weights. The bot creates its own settings/state on first run.
