"""farm/screens.py: the window named from the words the bot read (real OCR reads, 09-10.12)."""
import unittest

from farm.screens import where
from peva.hands.verify import Word


def W(text):
    return [Word(t, 0, 0, 1, 1) for t in text.split()]


class WhereTest(unittest.TestCase):
    def test_real_reads(self):
        cases = {
            "Hospital Charge Knight 257 Striker 128 - Select all 46 ration: 02:46: Heal Auto Help for Medical Aid": "Szpital",
            "Formation War Frenzy Buff Info PeaceShield' Defense Buff Gain buff after activation": "Tarcza / Buff Info",
            "Personal Intel Attack from: [ROXYIOG doktorb Units: 2,888 Ignore All": "Wywiad (atak)",
            "VICtORY DMGDea1t DMG Taken Rewards •Cöiitinue": "Raport bitwy",
            "Mail Report Jungle Favorite Alliance Contribution Daily Ranking Reward Claim All": "Poczta",
            "Alliance 772 Farm No alliance announcement yet. Alliance Techs Rankings Alliance Members Help Gifts": "Sojusz",
            "O Lv.6 Pound-To Owner MEA K, Capture Buff: Alliance Resources: Units Recommended: 2,100": "Okienko miasta",
            "78 + 6,849 Legendary hero Katrina's here! Limit: 1 Heroe al Dany S.": "Sklep",
            "@ 0/38 .Lv.19 Massive Resource Supplies 50 Instantly replenish 20 Ra ar Events": "Radar",
            "Chat World Chat ricnd Post Private Cha Notice @The hole farm": "Czat",
        }
        for text, name in cases.items():
            self.assertEqual(where(W(text)), name, text)

    def test_plain_base_unknown(self):
        self.assertIsNone(where(W("78 + 6,849 12:24:32")))
        self.assertIsNone(where([]))


if __name__ == "__main__":
    unittest.main()
