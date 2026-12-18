import json
import base64
import sqlite3
import tempfile
import unittest
from pathlib import Path

from scan.create_playground_db import create_playground_database
from scan.sandbox_reports import database_path, game_directory, parse_arguments, scan_database


class SandboxReportsTest(unittest.TestCase):
    def test_sandbox_path_layout(self):
        root = Path(r"C:\Sandbox\TestBox")
        self.assertEqual(
            database_path(root),
            root / "user/current/AppData/LocalLow/ReadyGo/LastZ/config.db",
        )
        self.assertEqual(game_directory(root), root / "user/current/AppData/LocalLow/ReadyGo/LastZ")

    def test_encrypted_or_unknown_file_is_diagnosed_without_sqlite(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            game = root / "game"
            game.mkdir()
            db = game / "config.db"
            db.write_bytes(bytes(range(256)) * 4)
            output = root / "output"

            result = scan_database(db, game, output)

            self.assertEqual(result["status"], "encrypted-or-not-sqlite")
            self.assertTrue((output / "scan.json").is_file())
            saved = json.loads((output / "scan.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["database"]["sqlite_header"], False)

    def test_sqlite_schema_and_maildata_without_decoder(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            game = root / "game"
            game.mkdir()
            db = game / "config.db"
            connection = sqlite3.connect(db)
            connection.execute(
                "CREATE TABLE MailData "
                "(uid TEXT, status INTEGER, type INTEGER, createTime INTEGER, contents TEXT)"
            )
            connection.execute(
                "INSERT INTO MailData VALUES (?, ?, ?, ?, ?)",
                (
                    "1",
                    0,
                    0,
                    0,
                    json.dumps(
                        {"scoutContent": base64.b64encode(b"payload").decode()}
                    ),
                ),
            )
            connection.commit()
            connection.close()

            result = scan_database(db, game, root / "output")

            self.assertEqual(result["status"], "sqlite")
            self.assertEqual(result["maildata"]["reports"], 1)
            self.assertEqual(result["maildata"]["decoded"], 0)
            reports = root / "output" / "reports"
            self.assertTrue((reports / "index.json").is_file())
            self.assertIsNotNone(next(reports.glob("scout_*/payload.bin"), None))

    def test_synthetic_playground_database_exports_chat(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            db = create_playground_database(root / "playground.db")
            result = scan_database(db, root, root / "output")

            self.assertEqual(result["status"], "sqlite")
            self.assertEqual(result["chatdata"]["messages"], 2)
            chat = json.loads(
                (root / "output" / "chat" / "chat.json").read_text(encoding="utf-8")
            )
            self.assertEqual(chat[0]["senderName"], "Test User")
            self.assertIn("synthetic", chat[1]["msg"])

    def test_watch_argument_is_available(self):
        arguments = parse_arguments(["--watch", "5", "--limit", "12"])
        self.assertEqual(arguments.watch, 5.0)
        self.assertEqual(arguments.limit, 12)


if __name__ == "__main__":
    unittest.main()

