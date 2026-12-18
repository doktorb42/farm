"""Nick/reply parsing on OCR-damaged strings (patterns seen in real reads)."""
import unittest

from peva.eyes.chat_parse import parse_bubble, parse_nick


class NickTests(unittest.TestCase):
    CASES = {
        "LV.27 [ABCD]Player One": (27, "ABCD", "Player One"),
        "V.27 [ABCD]Player": (27, "ABCD", "Player"),          # lost "L"
        ".30 [UA01Player": (30, "UA0", "Player"),               # lost "LV", ] read as 1
        "y 9 LV.27 [CURDIPlayer": (27, "CURD", "Player"),       # VIP badge noise, ] read as I
        "Y 1 - LV.27& [GURD]Player77": (27, "GURD", "Player77"),  # badge "Y 1" is not the level
        "V.27&NICK": (27, None, "NICK"),                         # gender icon read as &
        "v .25 [TKRR]NAME": (25, "TKRR", "NAME"),
    }

    def test_cases(self):
        for raw, (level, tag, name) in self.CASES.items():
            with self.subTest(raw=raw):
                n = parse_nick(raw)
                self.assertEqual((n.level, n.tag, n.name), (level, tag, name))

    def test_unparseable_kept_raw(self):
        self.assertEqual(parse_nick("-v.").display(), "-v.")


class ReplyTests(unittest.TestCase):
    def test_reply_split(self):
        b = parse_bubble("Reply SomeOne: Im an ang••• that was not it.")
        self.assertEqual((b.reply_to, b.quote, b.body), ("SomeOne", "Im an ang", "that was not it."))
        b = parse_bubble("Reply X: hi... real text")
        self.assertEqual((b.reply_to, b.body), ("X", "real text"))

    def test_plain_message(self):
        b = parse_bubble("  hello   world ")
        self.assertEqual((b.reply_to, b.body), (None, "hello world"))

    def test_reply_without_body(self):
        self.assertEqual(parse_bubble("Reply X:").reply_to, "X")


if __name__ == "__main__":
    unittest.main()


class ReplyLineTests(unittest.TestCase):
    def test_quote_ends_at_line_break_when_ellipsis_lost(self):
        from peva.eyes.chat_parse import parse_bubble
        b = parse_bubble("Reply Vic-ua: I used up a Huge congrats on T9s",
                         ("Reply Vic-ua: I used up a", "Huge congrats on", "T9s"))
        self.assertEqual(b.reply_to, "Vic-ua")
        self.assertEqual(b.quote, "I used up a")
        self.assertEqual(b.body, "Huge congrats on T9s")

    def test_without_lines_falls_back_to_whole_text(self):
        from peva.eyes.chat_parse import parse_bubble
        b = parse_bubble("Reply Vic-ua: I used up a Huge congrats")
        self.assertEqual(b.body, "I used up a Huge congrats")


class GenderSignTests(unittest.TestCase):
    def test_lone_token_from_gender_sign_is_dropped(self):
        self.assertEqual(parse_nick("V7 LV.26 9 NatK").name, "NatK")
        self.assertEqual(parse_nick("LV.26 Q NatK").name, "NatK")

    def test_multi_word_names_stay(self):
        self.assertEqual(parse_nick("LV.28 Cute Face").name, "Cute Face")
        self.assertEqual(parse_nick("LV.27 OG MotaX").name, "OG MotaX")
