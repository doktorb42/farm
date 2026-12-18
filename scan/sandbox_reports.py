"""Read-only Last Z report scanner for a Sandboxie installation.

This is the Sandboxie counterpart of the old BlueStacks/ADB ``scriptlastz``
reader.  It never writes inside the sandbox.  A database and any SQLite
sidecars are copied to a temporary directory before they are inspected.

The PC game may encrypt ``config.db``.  In that case the scanner produces a
small diagnostic report and stops; it deliberately does not try to bypass the
encryption.

Usage from the project root::

    venv\\Scripts\\python.exe -m scan.sandbox_reports
    venv\\Scripts\\python.exe -m scan.sandbox_reports --output scan\\output
    venv\\Scripts\\python.exe -m scan.sandbox_reports --database path\\config.db

``blackboxprotobuf`` is optional.  Without it, an unencrypted database can
still be inspected and report payloads are exported as ``payload.bin``.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

try:
    import blackboxprotobuf  # type: ignore
except ModuleNotFoundError:  # pragma: no cover - optional dependency
    blackboxprotobuf = None


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SANDBOX_ROOT = Path(
    os.environ.get("LASTZ_SANDBOX_ROOT", r"C:\Sandbox\doktorb\PEva")
)
GAME_RELATIVE_DIR = Path(
    "user/current/AppData/LocalLow/ReadyGo/LastZ"
)
DEFAULT_OUTPUT = PROJECT_ROOT / "scan" / "output"
TEST_COPY_DATABASE = PROJECT_ROOT / "scan" / "test_copy" / "config_readable.db"
TEST_OUTPUT = PROJECT_ROOT / "scan" / "test_output"
MAX_REPORTS = 300
SQLITE_MAGIC = b"SQLite format 3\x00"


def game_directory(sandbox_root: Path) -> Path:
    """Return the Last Z data directory inside a Sandboxie box."""

    return Path(sandbox_root) / GAME_RELATIVE_DIR


def database_path(sandbox_root: Path) -> Path:
    return game_directory(sandbox_root) / "config.db"


def _json_value(value: Any) -> Any:
    """Make blackboxprotobuf values safe for JSON output."""

    if isinstance(value, dict):
        return {str(k): _json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(v) for v in value]
    if isinstance(value, (bytes, bytearray, memoryview)):
        raw = bytes(value)
        return {
            "_type": "bytes",
            "length": len(raw),
            "base64": base64.b64encode(raw).decode("ascii"),
        }
    return value


def _load_json(value: Any) -> Any:
    if not isinstance(value, str) or not value.strip():
        return {}
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return {}


def _first_value(value: Any, key: str) -> str:
    if isinstance(value, dict):
        if isinstance(value.get(key), str):
            return value[key]
        for child in value.values():
            found = _first_value(child, key)
            if found:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _first_value(child, key)
            if found:
                return found
    return ""


def _safe_filename(value: str) -> str:
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(value))
    return value.strip(" ._")[:100] or "unknown"


def _format_time(value: Any) -> str:
    try:
        stamp = float(value) / 1000.0
        return dt.datetime.fromtimestamp(stamp).astimezone().strftime(
            "%Y-%m-%d %H:%M:%S"
        )
    except (TypeError, ValueError, OSError, OverflowError):
        return str(value or "")


def _copy_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _entropy(data: bytes) -> float:
    if not data:
        return 0.0
    counts = [0] * 256
    for byte in data:
        counts[byte] += 1
    size = len(data)
    return -sum(
        (count / size) * math.log2(count / size)
        for count in counts
        if count
    )


def _file_diagnostic(path: Path) -> dict[str, Any]:
    size = _copy_size(path)
    with path.open("rb") as handle:
        head = handle.read(16)
        sample = handle.read(64 * 1024 - 16)
        if size > 64 * 1024:
            handle.seek(max(0, size - 64 * 1024))
            sample += handle.read(64 * 1024)
    return {
        "name": path.name,
        "size": size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "sqlite_header": head == SQLITE_MAGIC,
        "header_hex": head.hex(" "),
        "entropy_sample": round(_entropy(sample), 3),
    }


@contextmanager
def _database_snapshot(source: Path) -> Iterator[Path]:
    """Copy config.db and all present sidecars into a temporary directory."""

    if not source.is_file():
        raise FileNotFoundError(f"Database not found: {source}")

    with tempfile.TemporaryDirectory(prefix="lastz-sandbox-scan-") as temp:
        target_dir = Path(temp)
        for suffix in ("", "-wal", "-shm", "-journal"):
            sidecar = source.with_name(source.name + suffix)
            if sidecar.is_file():
                shutil.copy2(sidecar, target_dir / sidecar.name)
        yield target_dir / source.name


def _database_files(game_dir: Path) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    if not game_dir.is_dir():
        return result
    for path in sorted(game_dir.iterdir(), key=lambda item: item.name.casefold()):
        if not path.is_file() or path.name.startswith("Player"):
            continue
        try:
            result.append(
                {
                    "name": path.name,
                    "size": path.stat().st_size,
                    "modified": dt.datetime.fromtimestamp(
                        path.stat().st_mtime
                    ).astimezone().isoformat(timespec="seconds"),
                }
            )
        except OSError:
            continue
    return result


def _sqlite_schema(path: Path) -> list[dict[str, Any]]:
    connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    connection.text_factory = str
    try:
        tables = connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' ORDER BY name"
        ).fetchall()
        schema: list[dict[str, Any]] = []
        for (name,) in tables:
            quoted = '"' + str(name).replace('"', '""') + '"'
            columns = connection.execute(f"PRAGMA table_info({quoted})").fetchall()
            row_count = connection.execute(
                f"SELECT COUNT(*) FROM {quoted}"
            ).fetchone()[0]
            schema.append(
                {
                    "name": str(name),
                    "rows": int(row_count),
                    "columns": [
                        {"name": str(row[1]), "type": str(row[2] or "")}
                        for row in columns
                    ],
                }
            )
        return schema
    finally:
        connection.close()


def _get_path(value: Any, *keys: str, default: Any = None) -> Any:
    current = value
    for key in keys:
        if not isinstance(current, dict) or key not in current:
            return default
        current = current[key]
    return current


def _as_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, dict):
        if "1" in value:
            return _as_int(value["1"], default)
        for child in value.values():
            result = _as_int(child, default)
            if result != default:
                return result
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _text(value: Any) -> str:
    if isinstance(value, dict):
        if isinstance(value.get("utf8"), str):
            return value["utf8"]
        encoded = value.get("base64")
        if isinstance(encoded, str):
            try:
                return base64.b64decode(encoded).decode("utf-8")
            except (ValueError, UnicodeDecodeError):
                return ""
    if isinstance(value, str):
        return value
    return ""


def _point(point_id: int) -> dict[str, int]:
    return {"pointId": point_id, "x": point_id % 1000 - 1, "y": point_id // 1000}


def _profile(profile: Any) -> dict[str, Any]:
    profile = profile if isinstance(profile, dict) else {}
    alliance = profile.get("7", {})
    alliance = alliance if isinstance(alliance, dict) else {}
    return {
        "uid": _text(profile.get("1")),
        "name": _text(profile.get("2")),
        "serverId": _as_int(profile.get("5")),
        "point": _point(_as_int(profile.get("6"))),
        "allianceTag": _text(alliance.get("2")),
        "allianceName": _text(alliance.get("3")),
    }


def _readable_report(kind: str, decoded: Any) -> dict[str, Any]:
    """Extract the stable high-value fields known from the old reader."""

    if kind == "scout":
        player = _get_path(decoded, "1", default={}) or {}
        player = player if isinstance(player, dict) else {}
        headquarters = _get_path(decoded, "2", default={}) or {}
        headquarters = headquarters if isinstance(headquarters, dict) else {}
        resources = []
        block = _get_path(decoded, "3", default={}) or {}
        for item in (block.get("1", []) if isinstance(block, dict) else []):
            if not isinstance(item, dict):
                continue
            resources.append(
                {
                    "resourceId": _as_int(item.get("1")),
                    "available": _as_int(item.get("2")),
                    "total": _as_int(item.get("4")),
                }
            )
        return {
            "kind": "scout",
            "player": {
                "alliance": _text(player.get("1")),
                "name": _text(player.get("2")),
                "serverId": _as_int(_get_path(player, "5", "1")),
                "x": _as_int(_get_path(player, "5", "2")),
                "y": _as_int(_get_path(player, "5", "3")),
                "uid": _text(player.get("6")),
            },
            "headquarters": {
                "currentHp": _as_int(headquarters.get("1")),
                "maxHp": _as_int(headquarters.get("2")),
                "level": _as_int(headquarters.get("5")),
            },
            "plunderableResources": {
                "plunderRatioPercent": _as_int(
                    block.get("3") if isinstance(block, dict) else 0
                ),
                "resources": resources,
            },
        }

    attacker = _profile(_get_path(decoded, "5", "2", default={}))
    defender = _profile(_get_path(decoded, "5", "3", default={}))
    return {
        "kind": "battle",
        "battleTime": _format_time(decoded.get("2") if isinstance(decoded, dict) else ""),
        "resultCode": _as_int(decoded.get("8") if isinstance(decoded, dict) else 0),
        "target": {
            "point": _point(_as_int(_get_path(decoded, "4", "3"))),
            "headquartersLevel": _as_int(_get_path(decoded, "5", "5", "4", "2")),
        },
        "attacker": attacker,
        "defender": defender,
    }


def _readable_text(report: dict[str, Any]) -> str:
    if report["kind"] == "scout":
        player = report["player"]
        hq = report["headquarters"]
        lines = [
            "LAST Z — SCOUT REPORT",
            f"Target: [{player['alliance']}] {player['name']}",
            f"Server: {player['serverId']} | X:{player['x']} Y:{player['y']}",
            f"HQ: level {hq['level']} | {hq['currentHp']}/{hq['maxHp']}",
            f"Plunder ratio: {report['plunderableResources']['plunderRatioPercent']}%",
            "Resources:",
        ]
        for item in report["plunderableResources"]["resources"]:
            lines.append(f"- {item['resourceId']}: {item['available']}")
        return "\n".join(lines) + "\n"

    return "\n".join(
        [
            "LAST Z — BATTLE REPORT",
            f"Battle time: {report['battleTime']}",
            f"Result code: {report['resultCode']}",
            f"Attacker: [{report['attacker']['allianceTag']}] {report['attacker']['name']}",
            f"Defender: [{report['defender']['allianceTag']}] {report['defender']['name']}",
            f"Target: X:{report['target']['point']['x']} Y:{report['target']['point']['y']}",
        ]
    ) + "\n"


def _decode_payload(encoded: str) -> tuple[bytes, Any, Any]:
    raw = base64.b64decode(re.sub(r"\s+", "", encoded), validate=True)
    if blackboxprotobuf is None:
        raise RuntimeError(
            "blackboxprotobuf is not installed; raw payload was preserved"
        )
    decoded, typedef = blackboxprotobuf.decode_message(raw)
    return raw, _json_value(decoded), _json_value(typedef)


def _export_maildata(database: Path, output: Path, limit: int) -> dict[str, Any]:
    output.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(
        f"file:{database.as_posix()}?mode=ro", uri=True, timeout=10
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    try:
        rows = connection.execute(
            """
            SELECT uid, status, type, createTime, contents
            FROM MailData
            WHERE contents LIKE '%scoutContent%'
               OR contents LIKE '%battleContent%'
            ORDER BY createTime DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    finally:
        connection.close()

    index: list[dict[str, Any]] = []
    for row in rows:
        contents = _load_json(row["contents"])
        scout = _first_value(contents, "scoutContent")
        battle = _first_value(contents, "battleContent")
        kind, encoded = ("scout", scout) if scout else ("battle", battle)
        if not encoded:
            continue

        mail_uid = str(row["uid"])
        created = _format_time(row["createTime"])
        folder = output / f"{kind}_{_safe_filename(created)}_{_safe_filename(mail_uid)}"
        folder.mkdir(parents=True, exist_ok=True)
        item: dict[str, Any] = {
            "mailUid": mail_uid,
            "kind": kind,
            "created": created,
            "decoded": False,
            "error": "",
            "folder": str(folder),
        }
        try:
            raw = base64.b64decode(re.sub(r"\s+", "", encoded), validate=True)
            (folder / "payload.bin").write_bytes(raw)
            if blackboxprotobuf is None:
                raise RuntimeError(
                    "blackboxprotobuf is not installed; raw payload was preserved"
                )
            _, decoded, typedef = _decode_payload(encoded)
            (folder / "decoded.json").write_text(
                json.dumps(decoded, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            (folder / "typedef.json").write_text(
                json.dumps(typedef, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            readable = _readable_report(kind, decoded)
            (folder / "readable.json").write_text(
                json.dumps(readable, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            (folder / "report.txt").write_text(_readable_text(readable), encoding="utf-8")
            item["decoded"] = True
            item["target"] = readable.get("player", {}).get("name", "") if kind == "scout" else readable.get("defender", {}).get("name", "")
        except Exception as error:  # preserve every row in the index
            item["error"] = f"{type(error).__name__}: {error}"
        (folder / "metadata.json").write_text(
            json.dumps(item, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        index.append(item)

    (output / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {
        "reports": len(index),
        "decoded": sum(1 for item in index if item["decoded"]),
        "output": str(output),
    }


def _export_chatdata(database: Path, output: Path, limit: int) -> dict[str, Any]:
    """Export the cached ChatData rows without sending or changing anything."""

    connection = sqlite3.connect(
        f"file:{database.as_posix()}?mode=ro", uri=True, timeout=10
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    try:
        columns = [
            str(row[1])
            for row in connection.execute('PRAGMA table_info("ChatData")')
        ]
        preferred = (
            "Key", "seqId", "group", "type", "roomId", "senderUid",
            "senderName", "serverTime", "sendLocalTime", "post", "msg",
            "msgMask", "isTranslating", "translateMsg", "originalLang",
            "targetLang", "attachmentId", "media",
        )
        selected = [name for name in preferred if name in columns]
        if not selected:
            return {"messages": 0, "output": str(output), "columns": columns}
        quoted = ", ".join('"' + name.replace('"', '""') + '"' for name in selected)
        rows = connection.execute(
            f'SELECT {quoted} FROM "ChatData" ORDER BY rowid DESC LIMIT ?',
            (limit,),
        ).fetchall()
    finally:
        connection.close()

    messages = [
        {name: row[name] for name in selected}
        for row in reversed(rows)
    ]
    output.mkdir(parents=True, exist_ok=True)
    (output / "chat.json").write_text(
        json.dumps(messages, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (output / "chat.jsonl").open("w", encoding="utf-8") as handle:
        for message in messages:
            handle.write(json.dumps(message, ensure_ascii=False) + "\n")
    return {
        "messages": len(messages),
        "output": str(output),
        "columns": selected,
    }


def scan_database(
    database: Path,
    game_dir: Path,
    output: Path,
    limit: int = MAX_REPORTS,
) -> dict[str, Any]:
    """Scan one local database and write a JSON diagnostic/export."""

    output.mkdir(parents=True, exist_ok=True)
    with _database_snapshot(database) as snapshot:
        diagnostic = _file_diagnostic(snapshot)
        result: dict[str, Any] = {
            "created": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "source": str(database),
            "database": diagnostic,
            "sandbox_files": _database_files(game_dir),
            "status": "unreadable",
            "schema": [],
            "maildata": None,
        }
        if diagnostic["sqlite_header"]:
            try:
                result["schema"] = _sqlite_schema(snapshot)
                result["status"] = "sqlite"
                table_names = [table["name"] for table in result["schema"]]
                if "MailData" in table_names:
                    result["maildata"] = _export_maildata(snapshot, output / "reports", limit)
                from scan import readable_export  # local import: avoids a cycle

                if readable_export.has_grouped_schema(table_names):
                    # Newer layout (mail_header + mail_detail): grouped export
                    # of chat, reports, mail and players.  See podsumowanie.txt.
                    result["grouped"] = readable_export.export_all(snapshot, output)
                elif "ChatData" in table_names:
                    result["chatdata"] = _export_chatdata(snapshot, output / "chat", limit)
            except sqlite3.DatabaseError as error:
                result["status"] = "sqlite-error"
                result["error"] = f"{type(error).__name__}: {error}"
        else:
            result["status"] = "encrypted-or-not-sqlite"
            result["note"] = (
                "The Sandboxie config.db has no SQLite header. "
                "No decryption or reverse engineering was attempted."
            )

    (output / "scan.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return result


def parse_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Read-only Last Z report/schema scan for Sandboxie."
    )
    parser.add_argument(
        "--sandbox-root",
        type=Path,
        default=DEFAULT_SANDBOX_ROOT,
        help=f"Sandboxie root (default: {DEFAULT_SANDBOX_ROOT})",
    )
    parser.add_argument(
        "--database",
        type=Path,
        help="Use this config.db instead of --sandbox-root.",
    )
    parser.add_argument(
        "--test-copy",
        action="store_true",
        help=(
            "Shortcut: read scan\\test_copy\\config_readable.db and write to "
            "scan\\test_output (unless --database/--output are given)."
        ),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help=f"Output directory (default: {DEFAULT_OUTPUT})",
    )
    parser.add_argument(
        "--limit", type=int, default=MAX_REPORTS, help="Maximum MailData reports."
    )
    parser.add_argument(
        "--watch",
        type=float,
        metavar="SECONDS",
        help="Keep watching and rescan after the database changes.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    arguments = parse_arguments(argv)
    if arguments.test_copy and arguments.database is None:
        arguments.database = TEST_COPY_DATABASE
    if arguments.output is None:
        arguments.output = TEST_OUTPUT if arguments.test_copy else DEFAULT_OUTPUT
    database = (
        arguments.database
        if arguments.database is not None
        else database_path(arguments.sandbox_root)
    )
    game_dir = (
        arguments.database.parent
        if arguments.database is not None
        else game_directory(arguments.sandbox_root)
    )
    if arguments.limit < 1:
        print("--limit must be positive")
        return 2
    if arguments.watch is not None and arguments.watch < 0.5:
        print("--watch must be at least 0.5 seconds")
        return 2

    last_signature: tuple[int, int] | None = None
    try:
        while True:
            try:
                stat = database.stat()
                signature = (stat.st_size, stat.st_mtime_ns)
            except FileNotFoundError:
                signature = None

            if signature != last_signature:
                try:
                    result = scan_database(
                        database=database,
                        game_dir=game_dir,
                        output=arguments.output,
                        limit=arguments.limit,
                    )
                except (FileNotFoundError, OSError, sqlite3.DatabaseError) as error:
                    if arguments.watch is None:
                        raise
                    # A new test copy may still be being written: retry later.
                    print(f"Waiting ({type(error).__name__}: {error})")
                    time.sleep(arguments.watch)
                    continue
                print(f"Status: {result['status']}")
                print(f"Database: {database}")
                print(f"Output: {arguments.output}")
                if result.get("maildata"):
                    print(f"MailData: {result['maildata']}")
                if result.get("chatdata"):
                    print(f"ChatData: {result['chatdata']}")
                if result.get("grouped"):
                    for name, info in result["grouped"].items():
                        if isinstance(info, dict) and "wiersze" in info:
                            print(f"  {name}: {info['wiersze']}")
                    print(f"Summary: {Path(arguments.output) / 'podsumowanie.txt'}")
                    for line in result["grouped"].get("_nowosci", []):
                        print(line)
                    print(f"Nowosci: {Path(arguments.output) / 'nowosci.txt'}")
                if result["status"] == "encrypted-or-not-sqlite":
                    print(result["note"])
                last_signature = signature

            if arguments.watch is None:
                return 0
            time.sleep(arguments.watch)
    except KeyboardInterrupt:
        print("\nWatch stopped.")
        return 0
    except (FileNotFoundError, OSError, sqlite3.DatabaseError) as error:
        print(f"ERROR: {type(error).__name__}: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

