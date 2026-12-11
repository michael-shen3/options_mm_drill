import math
import unittest

from engine import Game, GameError
from engine.pricing import b76


class PricingTests(unittest.TestCase):
    def test_put_call_parity(self):
        for K in (80, 100, 120):
            c, p = b76(100.0, K, 0.1, 0.2, "C"), b76(100.0, K, 0.1, 0.2, "P")
            self.assertAlmostEqual(c["p"] - p["p"], 100.0 - K, places=10)

    def test_gamma_matches_finite_difference(self):
        e = 1e-3
        fd = (b76(100 + e, 100, 0.1, 0.2, "C")["d"] - b76(100 - e, 100, 0.1, 0.2, "C")["d"]) / (2 * e)
        self.assertAlmostEqual(b76(100, 100, 0.1, 0.2, "C")["g"], fd, places=5)


class GameTests(unittest.TestCase):
    def setUp(self):
        self.g = Game(nk=3, seed=7)

    def test_session_starts_in_setup_with_fixed_strikes(self):
        g = self.g
        self.assertEqual(g.phase, "setup")
        self.assertEqual(len(g.ks), 7)
        steps = {b - a for a, b in zip(g.ks, g.ks[1:])}
        self.assertEqual(len(steps), 1)
        ks = list(g.ks)
        g.start()
        for _ in range(30):
            g.quote(g.cur["theo"] - 0.1, g.cur["theo"] + 0.1)
            g.next()
        self.assertEqual(g.ks, ks)

    def test_screen_quotes_bracket_theo(self):
        for q in self.g.q.values():
            self.assertLessEqual(q["b"], q["p"] + 1e-9)
            self.assertGreaterEqual(q["a"], q["p"] - 1e-9)

    def test_fills_only_book_edge(self):
        g = self.g
        g.start()
        for i in range(100):
            s = g.cur
            before = g.total() - g.edge
            g.quote(s["theo"] - 0.3, s["theo"] - 0.1)  # bid above theo-ish to get filled sometimes
            self.assertAlmostEqual(g.total() - g.edge, before, places=6)
            before = g.total() - g.edge
            try:
                g.trade_option(f"C{g.atm_k()}", "a", 10)
            except GameError:
                pass
            self.assertAlmostEqual(g.total() - g.edge, before, places=6)
            g.next()

    def test_depth_walks_levels(self):
        g = self.g
        k = f"P{g.atm_k()}"
        levels = [dict(l) for l in g.dp[k]["b"]]
        total = sum(l["n"] for l in levels)
        sold = 0
        while g.dp[k]["b"]:
            g.trade_option(k, "b", 10)
            sold += 1
        self.assertEqual(g.pos[k], -total)
        with self.assertRaises(GameError):
            g.trade_option(k, "b", 10)

    def test_validation(self):
        g = self.g
        with self.assertRaises(GameError):
            g.next()
        g.start()
        with self.assertRaises(GameError):
            g.quote(1.0, 1.0)
        with self.assertRaises(GameError):
            g.new_session(nk=9)
        with self.assertRaises(GameError):
            g.new_session(nk=3, days=0)
        with self.assertRaises(GameError):
            g.new_session(nk=3, vol=500)

    def test_user_settings_and_delta_reach(self):
        g = Game(nk=3, days=30, vol=20, seed=3)
        self.assertEqual(g.days, 30)
        self.assertAlmostEqual(g.atm, 0.20)
        deltas = [g.q[f"C{K}"]["d"] for K in g.ks]
        self.assertGreater(deltas[0], 0.8)
        self.assertLess(deltas[-1], 0.2)

    def test_all_structure_types_appear(self):
        g = Game(nk=3, seed=11)
        g.start()
        seen = set()
        for _ in range(400):
            seen.add(g.cur["t"])
            g.quote(g.cur["theo"] - 0.1, g.cur["theo"] + 0.1)
            g.next()
        self.assertEqual(len(seen), 13)


if __name__ == "__main__":
    unittest.main()
