import json
import unittest

from app import app
from engine import Game
from engine import coach
from engine.pricing import TICK


class CoachTests(unittest.TestCase):
    def setUp(self):
        self.g = Game(nk=3, seed=7)
        self.g.start()

    def test_best_quote_is_centred_and_beats_others(self):
        th, sw = 2.37, 0.6
        b, a, ev = coach.best_quote(th, sw)
        self.assertLessEqual(abs((a + b) / 2 - th), TICK)
        for bb, aa in ((th - 0.07, th + 0.03), (th - 0.47, th + 0.53), (th - 0.17, th + 0.23)):
            self.assertGreaterEqual(ev + 1e-12, coach.ev_quote(th, sw, bb, aa))
        self.assertLess(coach.ev_quote(th, sw, th + 0.1, th + 0.3), 0)  # bid through theo loses money

    def test_quote_outside_theo_is_bad(self):
        s = self.g.cur
        self.g.quote(s["theo"] + 0.2, s["theo"] + 0.4)
        self.assertEqual(self.g.last["coach"]["verdict"], "bad")
        self.assertEqual(self.g.review["kind"], "quote")

    def test_centred_quote_at_best_width_is_good(self):
        s = self.g.cur
        b, a, _ = coach.best_quote(s["theo"], s["sw"])
        self.g.quote(b, a)
        self.assertEqual(self.g.last["coach"]["verdict"], "good")

    def test_intent_hides_premium_until_reveal(self):
        it = self.g.state()["cur"]["intent"]
        self.assertFalse(it["net"])
        self.assertEqual(it["be"], [])
        self.assertNotIn(f"{self.g.cur['theo']:.2f}", it["pay"])
        s = self.g.cur
        self.g.quote(s["theo"] - 0.1, s["theo"] + 0.1)
        self.assertTrue(self.g.state()["cur"]["intent"]["net"])

    def test_straddle_breakevens(self):
        K = self.g.atm_k()
        L = [{"cp": "C", "K": K, "r": 1}, {"cp": "P", "K": K, "r": 1}]
        it = coach.intent(self.g, "Straddle", L, 50, price=3.0, cust="bid")
        self.assertEqual(it["be"], [K - 3.0, K + 3.0])
        self.assertIn("buy", it["who"])

    def test_every_structure_type_has_an_intent(self):
        g = Game(nk=4, seed=11)
        g.start()
        seen = set()
        for _ in range(300):
            seen.add(g.cur["t"])
            it = g.state()["cur"]["intent"]
            self.assertTrue(it["buyer"] and it["seller"] and it["sig"])
            g.quote(g.cur["theo"] - 0.1, g.cur["theo"] + 0.1)
            g.next()
        self.assertEqual(len(seen), 13)

    def test_futures_hedge_is_reviewed(self):
        g = self.g
        g.trade_futures(1, 60)
        self.assertEqual(g.review["verdict"], "bad")          # added delta outside the band
        chk = g.state()["book"]
        self.assertTrue(chk["dOut"])
        g.trade_futures(-1, 60)
        self.assertEqual(g.review["verdict"], "good")
        self.assertAlmostEqual(g.greeks()["d"], 0.0)

    def test_option_hedge_cuts_vega(self):
        g = self.g
        g.pos[f"C{g.atm_k()}"] = 600
        V = g.greeks()["v"]
        self.assertGreater(V, coach.VEGA_LIMIT)
        h = coach.option_hedge(g, V)
        self.assertEqual(h["side"], "Sell")
        self.assertLess(abs(V + h["dv"]), abs(V))

    def test_option_hedge_does_not_add_delta(self):
        g = self.g
        g.pos[f"C{g.ks[4]}"] = -400
        g.pos[f"P{g.ks[2]}"] = -400
        g.fn = 0
        g.fn = round(80 - g.greeks()["d"])        # long 80 delta, short vega
        gk = g.greeks()
        self.assertLess(gk["v"], -coach.VEGA_LIMIT)
        h = coach.option_hedge(g, gk["v"], gk["d"])
        self.assertEqual(h["side"], "Buy")
        self.assertLessEqual(h["dd"], 0)          # a put, so it cuts the long delta rather than adding to it

    def test_board_review(self):
        g = self.g
        for _ in range(60):
            if any(o["ord"] for o in g.tr):
                break
            g.quote(g.cur["theo"] - 0.1, g.cur["theo"] + 0.1)
            g.next()
        i = next(i for i, o in enumerate(g.tr) if o["ord"])
        o = g.tr[i]
        od = dict(o["ord"])
        th = g.val(o["L"])["th"]
        edge = od["px"] - th if od["side"] == "bid" else th - od["px"]
        g.board_action(i, True)
        self.assertEqual(g.review["kind"], "board")
        if edge > 0:
            self.assertEqual(g.review["verdict"], "good")
        self.assertEqual(g.tr[i]["cv"]["verdict"], g.review["verdict"])

    def test_api_state_is_json(self):
        c = app.test_client()
        c.post("/api/start", json={})
        st = c.get("/api/state").get_json()["state"]
        q = c.post("/api/quote", json={"bid": 0.0, "ask": 99}).get_json()
        self.assertIn("coach", q["state"]["last"])
        c.post("/api/trade/futures", json={"dir": 1, "lots": 30})
        st = c.get("/api/state").get_json()["state"]
        self.assertEqual(st["review"]["kind"], "futures")
        self.assertIsNotNone(st["book"])
        json.dumps(st)


if __name__ == "__main__":
    unittest.main()
