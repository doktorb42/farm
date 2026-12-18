import json
import tempfile
import unittest
from pathlib import Path

from farm import gameversion


class GameVersionTest(unittest.TestCase):
    def test_new_hash_is_a_change(self):
        with tempfile.TemporaryDirectory() as d:
            game, man = Path(d) / "Game", Path(d) / "m.json"
            (game / "b").mkdir(parents=True)
            (game / "b" / "datatable_config_luatxt_aaa.bundle").write_bytes(b"x" * 10)
            (game / "b" / "other.bundle").write_bytes(b"y")
            self.assertEqual(gameversion.changed(game, man), [])          # nothing remembered yet
            gameversion.remember(gameversion.scan(game), "t", man)
            self.assertEqual(gameversion.changed(game, man), [])
            (game / "b" / "datatable_config_luatxt_aaa.bundle").rename(game / "b" / "datatable_config_luatxt_bbb.bundle")
            ch = gameversion.changed(game, man)
            self.assertIn("nowy: datatable_config_luatxt_bbb.bundle", ch)
            self.assertIn("zniknął: datatable_config_luatxt_aaa.bundle", ch)
            self.assertEqual(json.loads(man.read_text())["version"], "t")
