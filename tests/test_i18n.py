import ast
import glob
import re
import unittest

from farm import i18n
from farm.lang_en import EN


class TranslateTest(unittest.TestCase):
    def setUp(self):
        self.old = (i18n.LANG, i18n._EXACT, i18n._PATS, i18n._PHRASES)
        i18n.LANG = "en"
        i18n._EXACT, i18n._PATS, i18n._PHRASES = i18n._build()
        i18n._tr.cache_clear()

    def tearDown(self):
        i18n.LANG, i18n._EXACT, i18n._PATS, i18n._PHRASES = self.old
        i18n._tr.cache_clear()

    def test_lines(self):
        tr = i18n.tr
        self.assertEqual(tr("rajd na Boomera wysłany (3/5)"), "Boomer rally sent (3/5)")
        self.assertEqual(tr("zbieranie: wysłano 1 (oddziały 1, 2, 3) | napisu Gather nie odczytałam — klikam przycisk pod okienkiem pola"),
                         "gathering: sent 1 (squads 1, 2, 3) | Gather label not read — clicking the button under the tile popup")
        self.assertEqual(tr("trucki: splądrowane 2, odebrane własne 0, wysłane własne 0 (dzień złotych — odświeżane do S)"),
                         "trucks: plundered 2, own collected 0, own sent 0 (gold day — refreshed to S)")
        self.assertEqual(tr("wyjście do bazy: ruszyłeś myszą — przerwane"), "going to the base: you moved the mouse — stopped")
        self.assertEqual(tr("PLAN DNIA"), "DAY PLAN")
        self.assertEqual(tr("TARCZA 8H"), "SHIELD 8H")
        self.assertEqual(tr("coś zupełnie nowego"), "coś zupełnie nowego")    # unknown: left as it is

    def test_polish_is_untouched(self):
        i18n.LANG = "pl"
        self.assertEqual(i18n.tr("rajd na Boomera wysłany (3/5)"), "rajd na Boomera wysłany (3/5)")

    def test_placeholders_agree(self):
        for pl, en in EN.items():
            self.assertEqual(pl.count("{}"), en.count("{}"), pl)

    def test_every_log_line_of_the_bot_is_known(self):
        """Each r.log.append / note / status text in the code has its English."""
        missing = []
        for f in glob.glob("peva/hands/*.py") + glob.glob("farm/*.py"):
            if f.endswith(("sender.py", "lang_en.py", "i18n.py")):
                continue
            with open(f, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr == "append" and isinstance(node.func.value, ast.Attribute)
                        and node.func.value.attr == "log" and node.args):
                    continue
                a = node.args[0]
                if isinstance(a, ast.Constant) and isinstance(a.value, str):
                    t = a.value
                elif isinstance(a, ast.JoinedStr):
                    t = "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in a.values)
                else:
                    continue
                if re.search(r"[a-ząćęłńóśźż]{3}", t) and t not in EN and i18n.tr(t.replace("{}", "7")) == t.replace("{}", "7"):
                    missing.append(f"{f}: {t}")
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
