import unittest

from farm import season_plan as P


class SeasonPlanTest(unittest.TestCase):
    def setUp(self):
        self.t = P.table()
        # the farm after the operator's session 17.12 00:15 (Season Buildings screen)
        self.b = P.Base(frost_core=2100, icebloom=11200,
                        levels={"Smart Greenhouse Ⅰ": 2, "Smart Greenhouse Ⅱ": 2, "Smart Greenhouse Ⅲ": 3,
                                "Smart Greenhouse Ⅳ": 3, "Bio Lab": 2})

    def test_model_matches_the_game(self):
        self.assertEqual(self.b.icebloom_per_h(self.t), 3860)      # the game showed 3,859/H
        self.assertEqual(self.b.resistance(self.t), 120)           # and 120
        self.b.yield_bonus = 0.12                                  # Mastery Lv.4 (17.12 00:43)
        self.assertAlmostEqual(self.b.icebloom_per_h(self.t), 3860 * 1.12)
        self.b.yield_bonus = 0.0
        self.assertEqual(P.cost(self.t, "Bio Lab", 1), {"frost_core": 700, "icebloom": 1350})
        self.assertEqual(P.cost(self.t, "Smart Greenhouse Ⅰ", 1), {"frost_core": 1010, "icebloom": 0})

    def test_bio_lab_first_when_paid(self):
        b = P.Base(frost_core=5000, icebloom=40000, levels=dict(self.b.levels))
        self.assertEqual(P.next_step(b, 100, self.t)[0], "Bio Lab")

    def test_cores_short_means_wait(self):
        # Bio Lab 2->3 needs 1690 cores + 33000 Icebloom; no cores coming -> keep them for it
        b = P.Base(frost_core=1200, icebloom=30000, levels=dict(self.b.levels))
        self.assertIsNone(P.next_step(b, 1, self.t))

    def test_greenhouse_never_locked_or_unbuilt(self):
        b = P.Base(frost_core=99999, icebloom=0, levels={"Bio Lab": 2, "Smart Greenhouse Ⅰ": 1})
        step = P.next_step(b, 1000, self.t)
        self.assertEqual(step[0], "Smart Greenhouse Ⅰ")

    def test_simulation_grows_resistance(self):
        done = P.simulate(self.b, 400, 24 * 7, self.t)
        self.assertTrue(any(n == "Bio Lab" for _, n in done))
        self.assertGreater(self.b.resistance(self.t), 120)
