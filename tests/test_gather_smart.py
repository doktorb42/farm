import unittest

from peva.hands.recover import reconnect_button
from peva.hands.routines import least_first, stock_value
from peva.hands.verify import Word


def ws(*texts):
    return [Word(t, 600 + 10 * i, 400, 40, 12) for i, t in enumerate(texts)]


class GatherSmartTest(unittest.TestCase):
    def test_stock_value(self):
        self.assertEqual(stock_value("420.5M"), 420.5e6)
        self.assertEqual(stock_value("42.4K"), 42.4e3)
        self.assertEqual(stock_value("1,2B"), 1.2e9)
        self.assertIsNone(stock_value("100,399,405"))

    def test_least_first(self):
        self.assertEqual(least_first(["Farmland", "Lumberyard"], {"Farmland": 420.5e6, "Lumberyard": 422.5e6}, 3),
                         ["Farmland", "Lumberyard", "Farmland"])
        self.assertEqual(least_first(["Farmland", "Lumberyard"], {"Farmland": 100e6, "Lumberyard": 400e6}, 3),
                         ["Farmland"] * 3)
        self.assertEqual(least_first(["Farmland", "Lumberyard"], {}, 2), ["Farmland", "Lumberyard"])


class ReconnectTest(unittest.TestCase):
    def test_variants(self):
        self.assertIsNotNone(reconnect_button(ws("Connection", "error.", "Reconnect")))
        self.assertIsNotNone(reconnect_button(ws("Network", "unstable", "Retry")))
        self.assertIsNotNone(reconnect_button(ws("Disconnected", "Reconnect")))

    def test_never_login_or_shop(self):
        self.assertIsNone(reconnect_button(ws("Connection", "error", "Login", "Retry")))
        self.assertIsNone(reconnect_button(ws("Network", "Purchase", "Retry")))
        self.assertIsNone(reconnect_button(ws("Retry")))


if __name__ == "__main__":
    unittest.main()
