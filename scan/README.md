# Last Z Sandbox scan

This folder contains the Sandboxie/local-database rebuild of the old
`scriptlastz` report reader. It is read-only with respect to the sandbox:
`config.db` and its `-wal`, `-shm`, and `-journal` sidecars are copied to a
temporary directory before inspection.

Run from `D:\projekty\farmLastZ`:

```powershell
venv\Scripts\python.exe -m scan.sandbox_reports
```

To keep refreshing when the sandbox database changes, use watch mode:

```cmd
venv\Scripts\python.exe -m scan.sandbox_reports --sandbox-root C:\Sandbox\doktorb\PEva --output scan\live_output --watch 5
```

Stop it with `Ctrl+C`. Each detected change rewrites `scan.json` and, when
available, the `chat` and `reports` exports.

The default input is:

```text
C:\Sandbox\doktorb\PEva\user\current\AppData\LocalLow\ReadyGo\LastZ\config.db
```

Results are written under `scan\output`. The scanner writes `scan.json` with
the file diagnosis and SQLite schema. If `MailData` is readable, report
payloads are exported below `reports\`.

The PC game may store an encrypted `config.db`. In that case the scanner
reports `encrypted-or-not-sqlite` and does not attempt to decrypt it. Install
the optional protobuf decoder only when an unencrypted copy is available:

```powershell
venv\Scripts\python.exe -m pip install blackboxprotobuf
```

For a completely local playground database with synthetic chat rows:

```powershell
venv\Scripts\python.exe -m scan.create_playground_db
venv\Scripts\python.exe -m scan.sandbox_reports `
  --database scan\playground\lastz_playground.db `
  --output scan\playground\output
```

The example chat is exported to `scan\playground\output\chat\chat.json`.
It is generated test data and does not come from the Sandboxie box.

## Decrypted test copy (grouped export)

Put a readable copy at `scan\test_copy\config_readable.db` and run:

```cmd
venv\Scripts\python.exe -m pip install bbpb
venv\Scripts\python.exe -m scan.sandbox_reports --test-copy
```

Add `--watch 5` to re-export automatically every time a new copy is saved
there (a half-copied file is simply retried on the next check).

When the database uses the `mail_header` + `mail_detail` layout,
`scan\readable_export.py` writes everything grouped into `scan\test_output`:

```text
podsumowanie.txt     row counts and date range of every file
czat\                sojusz.csv, kraj.csv, prywatne.csv
raporty\             zwiad.csv, bitwy.csv, raporty.jsonl
poczta\              zbieranie.csv, ciezarowki.csv, straty.csv,
                     rankingi.csv, wszystkie_maile.csv
gracze\              gracze.csv
```

CSV files use `;` and UTF-8 with BOM, so they open directly in Excel.

Two text reports are written next to them (`scan\account_report.py`):

* `konto.txt` – everything the database says about its owner's account:
  profile, former names, battles won/lost, loot, units lost, who attacked
  or scouted the base, favourite targets, events and chat partners.
* `nowosci.txt` – what is new since the previous run: attacks on and scouts
  of the base first, then new mails and chat messages.  The previous state
  is kept in `.stan.json` in the output folder; delete it to start over.
  In `--watch` mode the most important lines are also printed.

### Game texts

Mail titles and bodies are stored as text ids. `scan\game_texts_en.json`
holds the game's English texts (extracted from the game's
`datatable_lang_localization_*.bundle`), so `wszystkie_maile.csv` shows the
same titles and sentences as the game. After a game update refresh it with:

```cmd
venv\Scripts\python.exe -m pip install UnityPy
venv\Scripts\python.exe -m scan.game_texts --sandbox-root C:\Sandbox\doktorb\PEva
```

Item names come from `scan\game_items_en.json` (1142 items), built from the
goods table dump in `badania\dane\resource_test_copy\goods_runtime.json`.  After a new
dump, rebuild it with:

```cmd
venv\Scripts\python.exe -m scan.game_texts --goods badania\dane\resource_test_copy\goods_runtime.json
```

For a different box or a test copy:

```powershell
venv\Scripts\python.exe -m scan.sandbox_reports `
  --sandbox-root C:\Sandbox\doktorb\PEva `
  --output scan\output
```

## Live export next to the bot

```cmd
venv\Scripts\python.exe -m scan.live
```

Watches `config.db` in the Sandbox box.  After every change (once the file
has been stable for 2 s) it copies the database with its side files to
`scan\test_copy\`, runs the project's decrypt step on that copy
(`badania\skrypty\decrypt_config_db.py`; the game's own file is never
opened by it), exports to `scan\test_output\` and prints:

* every new mail with two delays: when the game wrote it to the database
  ("w bazie po … s") and when the export saw it ("u nas po … s");
* the `nowosci.txt` alarms (attacks on and scouts of the base).

Log: `diagnostics\scan_live_RRRR-MM-DD.log`.  `--raz` = one pass,
`--co 5` = check every 5 s.  It never clicks and never writes into the game.

## Live scan from an Android phone over USB

Unlock the phone, select **File transfer**, and keep it connected. From the
project root, run:

```powershell
.\scan\phone_live.ps1
```

This polls the MTP-visible
`Android/data/com.readygo.barrel.gp/files/config.db` every 15 seconds. It
copies a stable version to `scan\phone_live\current\`, checks SQLite
integrity, and runs the report scanner into `scan\phone_live\output\`.
It prints the newest cached mail at startup and prints newly added mail after
later database changes. Stop it with `Ctrl+C`. For one snapshot only, add
`-Once`.

The phone watcher reads only the shared app files exposed over USB. It does
not access Android's private app storage. The reports can contain cached
chat and mail data; keep `scan\phone_live\output\` private.

