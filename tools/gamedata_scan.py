"""Przegląd struktury lokalnych danych gry (tylko odczyt, bez treści).

Uruchomienie (w folderze projektu):
    venv\\Scripts\\python.exe tools\\gamedata_scan.py

Co robi:
- kopiuje config.db (i ewentualne -wal/-shm/-journal) do folderu tymczasowego
  i otwiera KOPIĘ; plików gry nie zmienia,
- wypisuje tabele, kolumny, liczbę wierszy i "kształt" danych w kolumnach
  (liczba, tekst, JSON z nazwami kluczy, base64, zlib/gzip, binarne...),
- NIE wypisuje treści wiadomości, tokenów ani innych wartości
  (wyjątek: najnowszy czas w kolumnach z "time" w nazwie),
- opcjonalnie (gdy jest pakiet regipy) to samo dla rejestru piaskownicy: same
  nazwy kluczy i wartości, typ i rozmiar.

Wynik: diagnostics/gamedata_scan.txt
"""
from __future__ import annotations

import base64
import binascii
import datetime as dt
import json
import re
import shutil
import sqlite3
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SANDBOX = Path(r"C:\Sandbox\doktorb\PEva")
GAME_DIR = SANDBOX / r"user\current\AppData\LocalLow\ReadyGo\LastZ"
DB_NAME = "config.db"
SAMPLE = 400          # ile wierszy na tabelę oglądamy do opisu kształtu
MAX_KEYS = 25         # ile nazw kluczy JSON pokazać

_B64 = re.compile(r"^[A-Za-z0-9+/=_-]{16,}$")
_HEX = re.compile(r"^[0-9a-fA-F]{16,}$")


def shape(v) -> str:
    """Jednym słowem: jak wygląda wartość. Nigdy nie zwraca samej treści."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int):
        return "int"
    if isinstance(v, float):
        return "float"
    if isinstance(v, (bytes, bytearray, memoryview)):
        b = bytes(v)
        if not b:
            return "empty"
        if b[:2] == b"\x1f\x8b":
            return "gzip"
        if b[:1] == b"\x78" and len(b) > 2 and b[1] in (0x01, 0x5E, 0x9C, 0xDA):
            return "zlib"
        try:
            return "bytes:" + shape(b.decode("utf-8"))
        except UnicodeDecodeError:
            return "binary"
    s = str(v)
    t = s.strip()
    if not t:
        return "empty"
    if t[:1] in "{[":
        try:
            json.loads(t)
            return "json"
        except ValueError:
            pass
    if re.fullmatch(r"-?\d+", t):
        return "digits"
    if _HEX.match(t) and len(t) % 2 == 0:
        return "hex"
    if _B64.match(t) and len(t) >= 24:
        try:
            raw = base64.b64decode(t + "=" * (-len(t) % 4), altchars=b"-_" if ("-" in t or "_" in t) else None)
            if raw[:2] == b"\x1f\x8b":
                return "base64(gzip)"
            if raw[:1] == b"\x78":
                return "base64(zlib)"
            return "base64"
        except (binascii.Error, ValueError):
            pass
    printable = sum(ch.isprintable() for ch in t) / len(t)
    return "text" if printable > 0.95 else "garbled"


def json_keys(v) -> list[str]:
    try:
        o = json.loads(v if isinstance(v, str) else bytes(v).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, TypeError):
        return []
    if isinstance(o, list):
        o = next((x for x in o if isinstance(x, dict)), {})
    return list(o.keys()) if isinstance(o, dict) else []


def _size(v) -> int:
    if v is None:
        return 0
    if isinstance(v, (bytes, bytearray, memoryview)):
        return len(bytes(v))
    return len(str(v))


def _when(v) -> str | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if x > 1e12:
        x /= 1000.0
    if not 1.5e9 < x < 2.2e9:
        return None
    return dt.datetime.fromtimestamp(x).strftime("%Y-%m-%d %H:%M")


def describe_column(name: str, values: list) -> str:
    shapes = Counter(shape(v) for v in values)
    sizes = [_size(v) for v in values if v is not None]
    parts = [", ".join(f"{k}×{n}" for k, n in shapes.most_common(4))]
    if sizes:
        parts.append(f"dł. śr {sum(sizes) // len(sizes)}, max {max(sizes)}")
    keys = Counter()
    for v in values:
        if shape(v) in ("json", "bytes:json"):
            keys.update(json_keys(v))
    if keys:
        parts.append("klucze JSON: " + ", ".join(k for k, _ in keys.most_common(MAX_KEYS)))
    if "time" in name.lower():
        times = [w for w in (_when(v) for v in values) if w]
        if times:
            parts.append(f"najnowszy: {max(times)}")
    return " | ".join(parts)


SQLITE_MAGIC = b"SQLite format 3\x00"


def entropy(b: bytes) -> float:
    """Bity na bajt: ~8.0 = szyfrowane/skompresowane, <6 = zwykłe dane."""
    import math
    if not b:
        return 0.0
    n = len(b)
    return -sum(c / n * math.log2(c / n) for c in Counter(b).values())


def header_report(path: Path) -> list[str]:
    """Opis nagłówka pliku, gdy SQLite go nie przyjmuje. Bez treści danych."""
    raw = path.read_bytes()
    head = raw[:16]
    out = [f"   rozmiar: {len(raw):,} B",
           f"   nagłówek SQLite: {'TAK' if head == SQLITE_MAGIC else 'NIE'}",
           f"   pierwsze 16 B (hex): {head.hex(' ')}",
           f"   same zera na początku: {'TAK' if not any(raw[:4096]) else 'NIE'}",
           f"   entropia 64 KB: {entropy(raw[:65536]):.2f} bit/B",
           f"   entropia całość: {entropy(raw):.2f} bit/B"]
    for ps in (1024, 4096, 8192, 16384, 65536):
        if len(raw) % ps == 0:
            out.append(f"   rozmiar dzieli się przez stronę {ps}")
    if head != SQLITE_MAGIC:
        pos = raw.find(SQLITE_MAGIC)
        out.append(f"   nagłówek SQLite w środku pliku: {pos if pos >= 0 else 'brak'}")
    return out


def scan_db(path: Path) -> list[str]:
    out: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        for suffix in ("", "-wal", "-shm", "-journal"):
            src = path.with_name(path.name + suffix)
            if src.exists():
                shutil.copy2(src, Path(tmp) / src.name)
                out.append(f"plik: {src.name} ({src.stat().st_size:,} B)")
        con = sqlite3.connect(Path(tmp) / path.name)
        try:
            con.text_factory = bytes
            tables = [r[0].decode() for r in con.execute(
                "select name from sqlite_master where type='table' order by name")]
            out.append(f"tabel: {len(tables)}")
            for t in tables:
                q = '"' + t.replace('"', '""') + '"'
                rows = con.execute(f"select count(*) from {q}").fetchone()[0]
                cols = con.execute(f"pragma table_info({q})").fetchall()
                out.append("")
                out.append(f"== {t}  (wierszy: {rows})")
                if not rows:
                    out.append("   " + ", ".join(c[1].decode() for c in cols))
                    continue
                sample = con.execute(f"select * from {q} order by rowid desc limit {SAMPLE}").fetchall()
                for i, c in enumerate(cols):
                    cname, ctype = c[1].decode(), (c[2] or b"").decode()
                    vals = [r[i] for r in sample]
                    out.append(f"   {cname} [{ctype}] — {describe_column(cname, vals)}")
        finally:
            con.close()
    return out


def scan_registry(hive: Path) -> list[str]:
    try:
        from regipy.registry import RegistryHive  # type: ignore
    except ImportError:
        return ["(rejestr pominięty: brak pakietu regipy — "
                "venv\\Scripts\\python.exe -m pip install regipy)"]
    out: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "RegHive"
        shutil.copy2(hive, copy)
        reg = RegistryHive(str(copy))
        for sk in reg.recurse_subkeys(as_json=False):
            p = sk.path or ""
            low = p.lower()
            if "microsoft" in low or "classes" in low or "policies" in low:
                continue
            for v in sk.values or []:
                out.append(f"   {p} :: {v.name} [{v.value_type}] — {shape(v.value)}, dł. {_size(v.value)}")
    return out or ["(brak kluczy poza Microsoft/Classes)"]


def main(argv: list[str]) -> int:
    game = Path(argv[1]) if len(argv) > 1 else GAME_DIR
    lines = [f"Przegląd danych gry — {dt.datetime.now():%Y-%m-%d %H:%M}",
             "Tylko struktura i kształt danych, bez treści.", ""]
    db = game / DB_NAME
    if db.exists():
        lines.append("### config.db")
        try:
            lines += scan_db(db)
        except sqlite3.DatabaseError as exc:
            lines += [f"SQLite nie otwiera pliku: {exc}", *header_report(db)]
        for extra in (game / "config.db.bak",
                      game / "com.Tivadar.Best.HTTP.v3" / "LocalCache" / "Database"):
            for f in ([extra] if extra.is_file() else sorted(extra.glob("*")) if extra.is_dir() else []):
                if not f.is_file():
                    continue
                lines += ["", f"### {f.relative_to(game)}"]
                try:
                    lines += scan_db(f)
                except sqlite3.DatabaseError as exc:
                    lines += [f"SQLite nie otwiera pliku: {exc}", *header_report(f)]
    else:
        lines.append(f"brak {db}")
    lines += ["", "### Pliki obok bazy (nazwa, rozmiar, kształt początku)"]
    for f in sorted(game.iterdir()):
        if f.is_file() and f.name != DB_NAME and not f.name.startswith("Player"):
            head = f.read_bytes()[:4096]
            lines.append(f"   {f.name} ({f.stat().st_size:,} B) — {shape(head)}")
    hive = SANDBOX / "RegHive"
    lines += ["", "### Rejestr piaskownicy (nazwy, bez wartości)"]
    lines += scan_registry(hive) if hive.exists() else [f"brak {hive}"]

    dest = ROOT / "diagnostics" / "gamedata_scan.txt"
    dest.parent.mkdir(exist_ok=True)
    dest.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    print(f"\nZapisano: {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
