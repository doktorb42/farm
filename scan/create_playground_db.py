"""Create a synthetic Last Z SQLite database for local scanner tests.

The fixture contains no copied game data, account identifiers, or network
capability. It is intentionally small and may be used to exercise ChatData
and MailData handling without the encrypted PC database.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


CHAT_COLUMNS = """
    Key TEXT,
    seqId INTEGER,
    "group" TEXT,
    type TEXT,
    roomId TEXT,
    senderUid TEXT,
    senderName TEXT,
    sendState INTEGER,
    serverTime INTEGER,
    sendLocalTime INTEGER,
    post TEXT,
    msg TEXT,
    msgMask TEXT,
    isTranslating INTEGER,
    translateMsg TEXT,
    originalLang TEXT,
    targetLang TEXT,
    attachmentId TEXT,
    media TEXT
"""


MAIL_COLUMNS = """
    uid TEXT,
    toUser TEXT,
    fromUser TEXT,
    fromName TEXT,
    title TEXT,
    subTitle TEXT,
    contents TEXT,
    status INTEGER,
    type INTEGER,
    createTime INTEGER,
    expireTime INTEGER,
    custom TEXT
"""


def create_playground_database(path: Path, *, force: bool = False) -> Path:
    path = Path(path)
    if path.exists() and not force:
        raise FileExistsError(f"Refusing to overwrite existing file: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()

    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    connection = sqlite3.connect(path)
    try:
        connection.execute(f"CREATE TABLE ChatData ({CHAT_COLUMNS})")
        connection.execute(f"CREATE TABLE MailData ({MAIL_COLUMNS})")
        connection.execute(
            "CREATE TABLE RoomData "
            "(Key TEXT, roomId TEXT, name TEXT, lastMsgTime INTEGER)"
        )
        connection.executemany(
            """
            INSERT INTO ChatData
            (Key, seqId, "group", type, roomId, senderUid, senderName,
             sendState, serverTime, sendLocalTime, post, msg, msgMask,
             isTranslating, translateMsg, originalLang, targetLang,
             attachmentId, media)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    "playground-1", 1, "alliance", "text", "room-test",
                    "user-001", "Test User", 1, now_ms - 2000, now_ms - 2000,
                    "", "Hello from the local playground.", "", 0, "", "en", "en", "", "",
                ),
                (
                    "playground-2", 2, "alliance", "text", "room-test",
                    "user-002", "Second User", 1, now_ms - 1000, now_ms - 1000,
                    "", "This message is synthetic test data.", "", 0, "", "en", "en", "", "",
                ),
            ],
        )
        connection.execute(
            "INSERT INTO RoomData VALUES (?, ?, ?, ?)",
            ("room-1", "room-test", "Playground room", now_ms - 1000),
        )
        connection.execute(
            "INSERT INTO MailData "
            "(uid, status, type, createTime, contents) VALUES (?, ?, ?, ?, ?)",
            ("mail-playground-1", 0, 0, now_ms, json.dumps({"note": "fixture"})),
        )
        connection.commit()
    finally:
        connection.close()
    return path


def parse_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create a synthetic Last Z SQLite fixture.")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("scan/playground/lastz_playground.db"),
    )
    parser.add_argument("--force", action="store_true", help="Overwrite the explicit output path.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    arguments = parse_arguments(argv)
    try:
        path = create_playground_database(arguments.output, force=arguments.force)
    except (FileExistsError, OSError, sqlite3.DatabaseError) as error:
        print(f"ERROR: {type(error).__name__}: {error}")
        return 1
    print(f"Created synthetic database: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

