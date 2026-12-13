import unittest

from app import app
from engine import Game, GameError


def play(g, n):
    for _ in range(n):
        g.quote(g.cur["theo"] - 0.1, g.cur["theo"] + 0.1)
        g.next()


class DrillTests(unittest.TestCase):
    def test_drill_stops_after_its_length(self):
        g = Game(nk=3, seed=4, rounds=9)
        g.start()
        play(g, 8)
        self.assertEqual(g.round, 9)
        self.assertEqual(g.phase, "quote")
        g.quote(g.cur["theo"] - 0.1, g.cur["theo"] + 0.1)
        g.next()
        self.assertEqual(g.phase, "done")
        self.assertEqual(g.round, 9)
        st = g.state()
        self.assertEqual(st["summary"]["rounds"], 9)
        self.assertEqual(st["summary"]["score"], g.score)
        self.assertEqual(sum(st["summary"]["verdicts"].values()), 9)
        self.assertIsNotNone(st["summary"]["weakest"])
        self.assertAlmostEqual(st["summary"]["total"], st["summary"]["edge"] + st["summary"]["mtm"])

    def test_nothing_trades_once_done(self):
        g = Game(nk=3, seed=4, rounds=3)
        g.start()
        play(g, 3)
        self.assertEqual(g.phase, "done")
        self.assertFalse(any(o["ord"] for o in g.tr))
        for call in (g.next, lambda: g.trade_futures(1, 10), lambda: g.trade_option(f"C{g.atm_k()}", "a", 10),
                     lambda: g.board_action(0, True), lambda: g.quote(1.0, 2.0)):
            with self.assertRaises(GameError):
                call()

    def test_unlimited_keeps_going(self):
        g = Game(nk=3, seed=4)
        g.start()
        play(g, 60)
        self.assertEqual(g.phase, "quote")
        self.assertIsNone(g.state()["summary"])

    def test_new_session_resets_length(self):
        g = Game(nk=3, seed=4, rounds=9)
        g.new_session(3, rounds=None)
        self.assertIsNone(g.length)
        with self.assertRaises(GameError):
            g.new_session(3, rounds=0)

    def test_api_drill(self):
        c = app.test_client()
        st = c.post("/api/session", json={"nk": 2, "rounds": 3}).get_json()["state"]
        self.assertEqual(st["length"], 3)
        c.post("/api/start", json={})
        for _ in range(3):
            c.post("/api/quote", json={"bid": 0.0, "ask": 99})
            st = c.post("/api/next", json={}).get_json()["state"]
        self.assertEqual(st["phase"], "done")
        self.assertEqual(st["summary"]["rounds"], 3)
        r = c.post("/api/trade/futures", json={"dir": 1, "lots": 5})
        self.assertEqual(r.status_code, 400)


    def test_futures_move_every_n_rounds(self):
        g = Game(nk=3, seed=9, move_every=3)
        g.start()
        Fs, moved = [g.F], 0
        for r in range(1, 31):
            self.assertEqual(g.moves_in(), 3 - (r - 1) % 3)
            g.quote(g.cur["theo"] - 0.1, g.cur["theo"] + 0.1)
            g.next()
            Fs.append(g.F)
            if r % 3:
                self.assertEqual(Fs[-1], Fs[-2])       # quiet round: no move
            elif Fs[-1] != Fs[-2]:
                moved += 1
        self.assertGreater(moved, 3)

    def test_move_interval_and_length_are_validated(self):
        g = Game(nk=3, seed=9)
        for bad in (0, 1, 2, 11):
            with self.assertRaises(GameError):
                g.new_session(3, move_every=bad)
        for move, bad in ((3, 10), (3, 20), (4, 6), (5, 12), (3, 0)):
            with self.assertRaises(GameError):
                g.new_session(3, rounds=bad, move_every=move)
        for move, ok in ((3, 21), (4, 8), (7, 56), (10, 60)):
            g.new_session(3, rounds=ok, move_every=move)
            self.assertEqual((g.length, g.move_every), (ok, move))
        c = app.test_client()
        self.assertEqual(c.post("/api/session", json={"nk": 3, "move": 2}).status_code, 400)
        self.assertEqual(c.post("/api/session", json={"nk": 3, "move": 4, "rounds": 10}).status_code, 400)
        self.assertEqual(c.post("/api/session", json={"nk": 3, "move": 4, "rounds": 12}).status_code, 200)

    def test_drill_ends_at_the_end_of_a_futures_block(self):
        for move, blocks in ((3, 3), (4, 2), (5, 2)):
            g = Game(nk=3, seed=11, rounds=move * blocks, move_every=move)
            g.start()
            levels = [g.F]
            while g.phase != "done":
                if g.round == g.length:
                    self.assertEqual(g.moves_in(), 1)      # the last round is the last of its block
                g.quote(g.cur["theo"] - 0.1, g.cur["theo"] + 0.1)
                g.next()
                if g.phase != "done" and g.round % move != 1:
                    self.assertEqual(g.F, levels[-1])      # no move inside a block
                levels.append(g.F)
            self.assertEqual(levels[-1], levels[-2])       # finishing the drill doesn't move the futures

    def test_theo_change_is_exact_and_validated(self):
        g = Game(nk=3, seed=3, move_every=3)
        F0, a0 = g.F, g.atm
        before = {k: q["p"] for k, q in g.q.items()}
        g.start()
        while g.F == F0:
            g.quote(g.cur["theo"] - 0.1, g.cur["theo"] + 0.1)
            g.next()
        ch = g.theo_change([{"key": k, "F": F0, "atm": a0} for k in g.q])
        for k, q in g.q.items():
            self.assertAlmostEqual(before[k] + ch[k], q["p"], places=10)
        for bad in (None, [{"key": "C1"}], [{"key": "X100", "F": F0, "atm": a0}], [{"key": next(iter(g.q)), "F": F0, "atm": 9}]):
            with self.assertRaises(GameError):
                g.theo_change(bad)
    def test_remark_time_is_kept_apart_from_quote_time(self):
        g = Game(nk=3, seed=5, rounds=3)
        g.start()
        g.t0 -= 10                                     # pretend the round has run for 10 seconds
        g.quote(g.cur["theo"] - 0.1, g.cur["theo"] + 0.1, remark={"sec": 4, "done": True})
        self.assertAlmostEqual(g.last["rm"]["sec"], 4)
        self.assertAlmostEqual(g.last["sec"], 6, delta=0.5)
        self.assertEqual(g.state()["hist"][0]["rm"], {"sec": 4.0, "done": True})
        g.next()
        g.t0 -= 2
        g.quote(g.cur["theo"] - 0.1, g.cur["theo"] + 0.1, remark={"sec": 99, "done": False})
        self.assertLessEqual(g.last["rm"]["sec"], 2.5)  # can't be longer than the round
        self.assertGreaterEqual(g.last["sec"], 0)
        g.next()
        g.quote(g.cur["theo"] - 0.1, g.cur["theo"] + 0.1, remark="junk")
        self.assertIsNone(g.last["rm"])
        g.next()
        self.assertEqual(g.summary()["remark"]["n"], 2)
        self.assertEqual(g.summary()["remark"]["done"], 1)
        self.assertAlmostEqual(g.summary()["remark"]["avg"], 4)

    def test_remark_through_api(self):
        c = app.test_client()
        c.post("/api/session", json={"nk": 3})
        c.post("/api/start", json={})
        r = c.post("/api/quote", json={"bid": 0.05, "ask": 50, "remark": {"sec": 0.5, "done": True}})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["state"]["last"]["rm"]["done"])

    def test_stale_orders_keep_their_price_for_one_round(self):
        g = Game(nk=3, seed=21, move_every=3)
        g.start()
        seen = refreshed = 0
        for _ in range(180):
            g.quote(g.cur["theo"] - 0.1, g.cur["theo"] + 0.1)
            before = {id(o): dict(o["ord"]) for o in g.tr if o["ord"]}
            g.next()
            for o in g.tr:
                od = o["ord"]
                if not od or id(o) not in before:
                    continue
                b = before[id(o)]
                if od.get("stale"):
                    seen += 1
                    self.assertEqual(od["px"], b["px"])          # still on the old market
                    self.assertEqual(od["refF"], b["refF"])
                    self.assertNotEqual(od["refF"], g.F)
                else:
                    th = g.val(o["L"])["th"]
                    self.assertEqual(od["refF"], g.F)            # repriced on the current market
                    self.assertAlmostEqual(g._ord_edge(od, th), od["off"], delta=0.026)
                    refreshed += bool(b.get("stale"))
        self.assertGreater(seen, 5)
        self.assertGreater(refreshed, 3)

    def test_picking_off_a_stale_order(self):
        for seed in range(200):
            g = Game(nk=3, seed=seed, move_every=3)
            g.start()
            for _ in range(45):
                hit = next((i for i, o in enumerate(g.tr) if o["ord"] and o["ord"].get("stale")
                            and g._ord_edge(o["ord"], g.val(o["L"])["th"]) > 0), None)
                if hit is not None:
                    break
                g.quote(g.cur["theo"] - 0.1, g.cur["theo"] + 0.1)
                g.next()
            if hit is None:
                continue
            g.board_action(hit, True)
            self.assertEqual(g.review["title"].split(":")[0], "Good pick-off")
            self.assertTrue(any("Stale order" in p["text"] for p in g.review["points"]))
            self.assertEqual(g.stale["taken"], 1)
            self.assertGreater(g.stale["edge"], 0)
            self.assertIn("stale", g.hist[0]["nm"])
            return
        self.fail("no stale chance found")


if __name__ == "__main__":
    unittest.main()
