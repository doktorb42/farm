"""Live export: copy the game's config.db, decrypt the copy, export, report.

Runs next to the bot as its own program (it never clicks and never touches
the game's files except to read them):

1. watches ``config.db`` in the Sandbox box;
2. when it changed and has been stable for a moment, copies it (with its
   -wal / -shm / -journal files) to ``scan\\test_copy\\``;
3. runs the project's own decrypt step on that COPY only
   (``badania\\skrypty\\decrypt_config_db.py``) -> ``config_readable.db``;
4. exports everything to ``scan\\test_output`` (CSV, konto.txt, nowosci.txt);
5. prints every new mail with the delay between the game event and the
   moment the export sees it - the measurement for an early attack warning.

Usage (from D:\\projekty\\farmLastZ)::

    venv\\Scripts\\python.exe -m scan.live            watch, every 5 s
    venv\\Scripts\\python.exe -m scan.live --raz      one pass and exit

The log goes to ``diagnostics\\scan_live_RRRR-MM-DD.log``.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sqlite3
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import account_report, game_texts, readable_export
from . import sandbox_reports as base

PROJECT = base.PROJECT_ROOT
COPY_DIR = PROJECT / "scan" / "test_copy"
OUTPUT = PROJECT / "scan" / "test_output"
DECRYPT = PROJECT / "badania" / "skrypty" / "decrypt_config_db.py"
SIDECARS = ("-wal", "-shm", "-journal")
# the bot reads this: the newest "Peace Shield Deactivated" mail (operator 15.12: the mail
# says when the shield ended -- a second source next to the bot's own reading of the timer)
SHIELD_SIGNAL = PROJECT / "diagnostics" / "tarcza_z_poczty.json"
SHIELD_OVER = "Peace Shield Deactivated"


def shield_signal(mails: list[dict], seen_at: float, path: Path = SHIELD_SIGNAL) -> float | None:
    """Write the newest shield-expired mail's time for the bot; -> that time or None."""

    import json
    ends = [m["time"] / 1000 for m in mails if readable_export._title(m["title"]) == SHIELD_OVER]
    if not ends:
        return None
    at = max(ends)
    try:
        old = json.loads(path.read_text(encoding="utf-8")).get("expired_at", 0)
    except (OSError, ValueError):
        old = 0
    if at > old:
        path.parent.mkdir(exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"expired_at": at, "seen_at": seen_at}), encoding="utf-8")
        tmp.replace(path)
    return at


def log(message: str) -> None:
    line = f"{dt.datetime.now():%H:%M:%S}  {message}"
    try:
        print(line, flush=True)
    except (UnicodeEncodeError, OSError, ValueError):
        # 17.12 03:13 - 18.12: started by main.py the console is cp1250 / nothing, and a mail
        # title with "√" stopped EVERY export (614x "UnicodeEncodeError") -- the screen copy is
        # only a convenience; the log file below is UTF-8 and always written
        pass
    folder = PROJECT / "diagnostics"
    folder.mkdir(exist_ok=True)
    with (folder / f"scan_live_{dt.date.today():%Y-%m-%d}.log").open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def signature(db: Path) -> tuple:
    """Size and modification time of the database and its side files."""

    parts = []
    for path in [db] + [db.with_name(db.name + s) for s in SIDECARS]:
        try:
            stat = path.stat()
            parts.append((path.name, stat.st_size, stat.st_mtime_ns))
        except FileNotFoundError:
            pass
    return tuple(parts)


def copy_database(db: Path, target_dir: Path) -> Path:
    """Copy the database and its side files; the game's files are only read."""

    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / "config.db"
    for suffix in ("",) + SIDECARS:
        source = db.with_name(db.name + suffix)
        destination = target_dir / ("config.db" + suffix)
        if source.is_file():
            shutil.copyfile(source, destination)
        elif destination.exists():
            destination.unlink()          # an old side file must not mix in
    return target


def decrypt(copy: Path, readable: Path, decrypt_script: Path, python: str) -> None:
    """Run the project's decrypt step on the copy (never on the game's file)."""

    if not decrypt_script.is_file():
        raise FileNotFoundError(f"Brak kroku odszyfrowania: {decrypt_script}")
    if copy.resolve().parent != COPY_DIR.resolve():
        raise RuntimeError("Odszyfrowanie dostałoby plik spoza scan\\test_copy - przerywam.")
    result = subprocess.run(
        [python, str(decrypt_script), str(copy), str(readable), "--force"],
        cwd=PROJECT, capture_output=True, text=True, timeout=120,
    )
    if result.returncode != 0:
        tail = (result.stderr or result.stdout).strip().splitlines()[-1:] or ["?"]
        raise RuntimeError(f"odszyfrowanie nie wyszło: {tail[0]}")


FULL_EXPORT_EVERY = 600      # s: full export without new mail (chat, players)


def new_mails(readable: Path, known: set[str]) -> list[dict]:
    """Mails in the decrypted copy that are not in ``known`` (header + contents)."""

    connection = sqlite3.connect(f"file:{readable.as_posix()}?mode=ro", uri=True)
    try:
        rows = connection.execute(
            "SELECT h.uid, h.type, h.create_time, h.title, d.contents "
            "FROM mail_header h LEFT JOIN mail_detail d ON d.uid = h.uid").fetchall()
    finally:
        connection.close()
    return [
        {"uid": str(uid), "type": base._as_int(t), "time": int(ct or 0),
         "title": title, "contents": contents}
        for uid, t, ct, title, contents in rows if str(uid) not in known
    ]


def describe(mail: dict, saved_at: float, seen_at: float, own: set[str]) -> tuple[str, bool]:
    """One log line for a new mail and whether it is an alarm (not from own)."""

    title = readable_export._title(mail["title"])
    sub = readable_export._subtitle(mail["title"])
    tab = readable_export.TAB_OF_TYPE.get(mail["type"], "?")
    when = mail["time"] / 1000
    stamp = dt.datetime.fromtimestamp(when).strftime("%H:%M:%S")
    delays = f"w bazie po {saved_at - when:.0f} s, u nas po {seen_at - when:.0f} s"
    alarm = False
    battle = base._first_value(base._load_json(mail["contents"]), "battleContent")
    if title == "You were scouted.":
        who = account_report._scouted_by(sub)
        alarm = not account_report.is_friend(who, own)
        title, sub = (f"ZWIAD: {who}" if alarm else f"zwiad (swój): {who}"), ""
    elif battle:
        try:
            _, decoded, _ = base._decode_payload(battle)
            b = readable_export._battle_report(decoded, mail["type"])
            op = b["opponent"]
            name = (f"[{op['allianceTag']}]" if op["allianceTag"] else "") + (op["name"] or "nie gracz")
            mine = account_report.is_friend(op["name"], own)
            alarm = b["side"] == "obrona" and not mine and bool(op["name"])
            title = (f"{'OBRONA' if b['side'] == 'obrona' else 'atak'} {b['result']}"
                     f"{' (swój)' if mine else ''}: {name}")
        except Exception as error:
            title = f"(raport bitwy - nie rozkodowany: {type(error).__name__})"
    text = (f"{'!! ' if alarm else ''}{stamp} [{tab}] {title or mail['type']}"
            + (f" - {sub[:70]}" if sub else "") + f"  ({delays})")
    return text, alarm


class Live:
    def __init__(self, python: str, decrypt_script: Path) -> None:
        self.python = python
        self.decrypt_script = decrypt_script
        self.known: set[str] | None = None        # None = first pass: baseline only
        self.last_export = float("-inf")   # first pass: full export too
        game_texts.load(base.DEFAULT_SANDBOX_ROOT)

    def one_pass(self, db: Path) -> None:
        t0 = time.monotonic()
        saved_at = max(m for _, _, m in signature(db)) / 1e9
        copy = copy_database(db, COPY_DIR)
        t_copy = time.monotonic()
        readable = COPY_DIR / "config_readable.db"
        decrypt(copy, readable, self.decrypt_script, self.python)
        t_dec = time.monotonic()
        mails = new_mails(readable, self.known or set())
        seen_at = time.time()
        t_fast = time.monotonic()
        timing = (f"kopia {t_copy - t0:.1f} s, odszyfrowanie {t_dec - t_copy:.1f} s, "
                  f"odczyt {t_fast - t_dec:.1f} s")

        shield_signal(mails, seen_at)
        if self.known is None:
            self.known = {m["uid"] for m in mails}
            log(f"start: zapamiętano {len(self.known)} maili ({timing}); "
                "od teraz każdy nowy mail z opóźnieniem")
            fresh = []
        else:
            fresh = sorted(mails, key=lambda m: m["time"])
            own = account_report.friends()
            for mail in fresh:
                text, _alarm = describe(mail, saved_at, seen_at, own)
                log(text)
            self.known |= {m["uid"] for m in fresh}

        if fresh or time.monotonic() - self.last_export > FULL_EXPORT_EVERY:
            t_exp = time.monotonic()
            result = base.scan_database(database=readable, game_dir=COPY_DIR, output=OUTPUT)
            self.last_export = time.monotonic()
            for line in (result.get("grouped") or {}).get("_nowosci", []):
                log(line)
            log(f"eksport gotowy ({timing}, pełny eksport {self.last_export - t_exp:.1f} s, "
                f"nowych maili: {len(fresh)})")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sandbox-root", type=Path, default=base.DEFAULT_SANDBOX_ROOT)
    parser.add_argument("--co", type=float, default=5.0, help="Co ile sekund sprawdzać.")
    parser.add_argument("--stabilna", type=float, default=2.0,
                        help="Ile sekund plik ma się nie zmieniać przed kopią.")
    parser.add_argument("--raz", action="store_true", help="Jeden przebieg i koniec.")
    parser.add_argument("--decrypt", type=Path, default=DECRYPT)
    args = parser.parse_args(argv)

    db = base.database_path(args.sandbox_root)
    live = Live(sys.executable, args.decrypt)
    log(f"pilnuję: {db}")
    last_done: tuple | None = None
    while True:
        try:
            current = signature(db)
            if not current:
                log("nie ma config.db - czy gra działa w tym boksie?")
            elif current != last_done:
                time.sleep(args.stabilna)
                if signature(db) == current:          # nothing written meanwhile
                    live.one_pass(db)
                    last_done = current
        except Exception as error:                     # keep watching
            log(f"błąd ({type(error).__name__}): {error} - spróbuję przy następnej zmianie")
            last_done = None if args.raz else signature(db)
            if args.raz:
                return 1
        if args.raz:
            return 0
        time.sleep(args.co)


if __name__ == "__main__":
    sys.exit(main())
