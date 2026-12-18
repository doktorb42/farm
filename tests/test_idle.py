"""PEva's own clicks/keys must not reset "operator AFK" time."""
import unittest

from peva.hands.win_input import OperatorIdle


class OperatorIdleTests(unittest.TestCase):
    def test_own_input_does_not_restart_afk(self):
        t = OperatorIdle()
        self.assertEqual(t.seconds(last_input=1000, now=31000), 30.0)   # operator gone 30 s
        t.mark_own(32000)                                              # PEva acts
        self.assertEqual(t.seconds(last_input=31990, now=33000), 32.0)  # still AFK since 1000

    def test_real_input_after_peva_counts(self):
        t = OperatorIdle()
        t.seconds(1000, 31000)
        t.mark_own(32000)
        self.assertEqual(t.seconds(last_input=40000, now=41000), 1.0)   # operator moved the mouse

    def test_tick_wraparound(self):
        t = OperatorIdle()
        self.assertEqual(t.seconds(0xFFFFF000, 0x00000800), 6.144)
