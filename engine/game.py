"""Game state for the options market-making drill.

One Game holds one session: the market (futures, vol surface, fixed strikes, screen depth),
the current structure request, your book, the structures board and all the stats.
"""
import math
import random
import time

from .pricing import MULT, TICK, FUT_TICK, b76, rnd, clamp, f2, sg, usd

TYPES = [
    "Call spread", "Put spread", "Straddle", "Strangle", "Call fly", "Put fly", "Iron fly",
    "Call condor", "Put condor", "Iron condor", "1x2 call spread", "1x2 put spread", "Risk reversal",
]


class GameError(ValueError):
    """A request the game can't accept (bad input or wrong phase). The message is shown to the user."""


def key(cp, K):
    return f"{cp}{K}"


def split_key(k):
    return k[0], int(k[1:])


class Game:
    def __init__(self, nk=3, days=None, vol=None, seed=None):
        self.rng = random.Random(seed)
        self.new_session(nk, days, vol)

    # ------------------------------------------------------------------ random helpers
    def ri(self, a, b):
        return self.rng.randint(a, b)

    def pick(self, seq):
        return self.rng.choice(seq)

    def gauss(self):
        return self.rng.gauss(0.0, 1.0)

    # ------------------------------------------------------------------ model
    def vol_k(self, K, F=None):
        """Skewed smile in standardised moneyness; flat beyond 3.5 standard deviations."""
        F = self.F if F is None else F
        x = clamp(math.log(K / F) / (self.atm * math.sqrt(self.T)), -3.5, 3.5)
        return max(self.atm * 0.5, self.atm * (1 + self.skew * x + self.curv * x * x))

    def prc(self, cp, K, F=None):
        F = self.F if F is None else F
        return b76(F, K, self.T, self.vol_k(K, F), cp)

    def atm_k(self):
        return min(self.ks, key=lambda K: abs(K - self.F))

    # ------------------------------------------------------------------ session
    def new_session(self, nk=3, days=None, vol=None):
        nk = int(nk)
        if nk < 1 or nk > 5:
            raise GameError("Strikes either side must be 1 to 5.")
        if days is not None and not (1 <= int(days) <= 365):
            raise GameError("Days to expiry must be a whole number from 1 to 365, or blank.")
        if vol is not None and not (5 <= float(vol) <= 100):
            raise GameError("ATM vol must be between 5 and 100, or blank.")
        r = self.rng
        self.nk = nk
        self.set_days, self.set_vol = days, vol
        self.Fb = rnd(85 + r.random() * 30, FUT_TICK)
        self.atm = float(vol) / 100 if vol is not None else 0.14 + r.random() * 0.16
        self.skew = -(0.06 + r.random() * 0.1)
        self.curv = 0.02 + r.random() * 0.04
        self.days = int(days) if days is not None else self.ri(14, 60)
        self.prevF = None
        self.F = self.F0 = self.Fb + FUT_TICK / 2
        self.T = self.days / 365

        # Even strike gap, sized so the outermost strikes sit near 10 and 90 delta.
        sl = self.atm * math.sqrt(self.T)

        def k_at(target):
            lo, hi = self.F * math.exp(-4 * sl), self.F * math.exp(4 * sl)
            for _ in range(80):
                m = math.sqrt(lo * hi)
                if self.prc("C", m)["d"] > target:
                    lo = m
                else:
                    hi = m
            return math.sqrt(lo * hi)

        K0 = round(self.F)
        self.step = max(1, round((k_at(0.1) - k_at(0.9)) / (2 * nk)))
        self.ks = [K0 + k * self.step for k in range(-nk, nk + 1) if K0 + k * self.step > 0]

        self.round = 0
        self.phase = "setup"
        self.cur = None
        self.last = None
        self.hist = []
        self.score = 0
        self.edge = 0.0
        self.pos = {}
        self.fn = 0
        self.cash = 0.0
        self.track = [{"r": 0, "tot": 0.0, "edge": 0.0}]
        self.attr = None
        self.tr = []
        self.news = []
        self.t0 = None
        self.mark()

    def step_market(self):
        """Move the futures (with a gentle pull back to the start) and drift the ATM vol."""
        self.prevF = self.F
        move = -0.05 * (self.F - self.F0) + self.gauss() * self.F * self.atm / math.sqrt(252) * 0.35
        self.Fb = rnd(self.Fb + move, FUT_TICK)
        self.atm = clamp(self.atm * (1 + self.gauss() * 0.015), 0.03, 1.5)

    def mark(self):
        """Reprice the screen and refill the depth."""
        self.F = self.Fb + FUT_TICK / 2
        self.T = self.days / 365
        self.q = {}
        for K in self.ks:
            v = self.vol_k(K)
            for cp in "CP":
                g = b76(self.F, K, self.T, v, cp)
                w = max(TICK, g["vg"] * 0.8)
                b = max(0.0, math.floor((g["p"] - w / 2) / TICK + 1e-7) * TICK)
                a = math.ceil((g["p"] + w / 2) / TICK - 1e-7) * TICK
                if a - b < TICK - 1e-9:
                    a = b + TICK
                self.q[key(cp, K)] = {**g, "v": v, "b": b, "a": a}

        def levels(p, dn, step, n):
            out = []
            for k in range(3):
                px = p + dn * k * step
                if dn < 0 and px < 1e-9:
                    break
                out.append({"p": px, "n": n})
                n = int(round(n * (1.4 + self.rng.random() * 0.6) / 10) * 10)
            return out

        self.dp = {}
        for k, q in self.q.items():
            self.dp[k] = {
                "b": levels(q["b"], -1, TICK, self.ri(1, 10) * 10) if q["b"] > 1e-9 else [],
                "a": levels(q["a"], 1, TICK, self.ri(1, 10) * 10),
            }
        self.dp["F"] = {
            "b": levels(self.Fb, -1, FUT_TICK, self.ri(5, 30) * 10),
            "a": levels(self.Fb + FUT_TICK, 1, FUT_TICK, self.ri(5, 30) * 10),
        }

    # ------------------------------------------------------------------ book
    def keys(self):
        return [k for k, n in self.pos.items() if n]

    def has_book(self):
        return self.fn != 0 or bool(self.keys())

    def greeks(self):
        d, g, v, t, val = float(self.fn), 0.0, 0.0, 0.0, self.fn * self.F
        for k in self.keys():
            n = self.pos[k]
            cp, K = split_key(k)
            p = self.prc(cp, K)
            d += n * p["d"]
            g += n * p["g"]
            v += n * p["vg"]
            t += n * p["th"]
            val += n * p["p"]
        return {"d": d, "g": g, "v": v * MULT, "t": t * MULT, "val": val}

    def total(self, g=None):
        g = g or self.greeks()
        return (g["val"] + self.cash) * MULT

    def _book_legs(self, L, direction, size, price):
        for l in L:
            k = key(l["cp"], l["K"])
            self.pos[k] = self.pos.get(k, 0) + direction * l["r"] * size
        self.cash -= direction * size * price

    # ------------------------------------------------------------------ structures
    def gen(self):
        ks, n = self.ks, len(self.ks)
        i0 = ks.index(self.atm_k())

        def ok(*js):
            return all(0 <= j < n for j in js)

        def w():
            return self.ri(1, 2)

        def o():
            return self.ri(1, max(1, math.ceil((n - 1) / 3)))

        def C(r, j):
            return {"cp": "C", "K": ks[j], "r": r}

        def P(r, j):
            return {"cp": "P", "K": ks[j], "r": r}

        K = ks.__getitem__
        cand = TYPES[:]
        while cand:
            t = self.pick(cand)
            for _ in range(60):
                if t == "Call spread":
                    a = i0 + self.ri(-1, 1); b = a + w(); js = [a, b]
                    mk = lambda: ([C(1, a), C(-1, b)], f"{K(a)}/{K(b)} call spread")
                elif t == "Put spread":
                    a = i0 + self.ri(-1, 1); b = a - w(); js = [a, b]
                    mk = lambda: ([P(1, a), P(-1, b)], f"{K(a)}/{K(b)} put spread")
                elif t == "Straddle":
                    k = i0 + (self.ri(-1, 1) if self.rng.random() < 0.25 else 0); js = [k]
                    mk = lambda: ([C(1, k), P(1, k)], f"{K(k)} straddle")
                elif t == "Strangle":
                    p = i0 - o(); c = i0 + o(); js = [p, c]
                    mk = lambda: ([P(1, p), C(1, c)], f"{K(p)}/{K(c)} strangle")
                elif t == "Call fly":
                    m = i0 + self.ri(-1, 1); d = w(); js = [m - d, m + d]
                    mk = lambda: ([C(1, m - d), C(-2, m), C(1, m + d)], f"{K(m - d)}/{K(m)}/{K(m + d)} call fly")
                elif t == "Put fly":
                    m = i0 + self.ri(-1, 1); d = w(); js = [m - d, m + d]
                    mk = lambda: ([P(1, m + d), P(-2, m), P(1, m - d)], f"{K(m + d)}/{K(m)}/{K(m - d)} put fly")
                elif t == "Iron fly":
                    m = i0; d = w(); js = [m - d, m + d]
                    mk = lambda: ([P(-1, m - d), P(1, m), C(1, m), C(-1, m + d)], f"{K(m - d)}/{K(m)}/{K(m + d)} iron fly")
                elif t == "Call condor":
                    a = i0 + self.ri(-2, 0); d = w(); g = self.ri(1, 2); js = [a, a + 2 * d + g]
                    mk = lambda: ([C(1, a), C(-1, a + d), C(-1, a + d + g), C(1, a + 2 * d + g)],
                                  f"{K(a)}/{K(a + d)}/{K(a + d + g)}/{K(a + 2 * d + g)} call condor")
                elif t == "Put condor":
                    a = i0 + self.ri(0, 2); d = w(); g = self.ri(1, 2); js = [a, a - 2 * d - g]
                    mk = lambda: ([P(1, a), P(-1, a - d), P(-1, a - d - g), P(1, a - 2 * d - g)],
                                  f"{K(a)}/{K(a - d)}/{K(a - d - g)}/{K(a - 2 * d - g)} put condor")
                elif t == "Iron condor":
                    p = i0 - self.ri(0, 1); c = p + self.ri(1, 2); d = w(); js = [p - d, c + d]
                    mk = lambda: ([P(-1, p - d), P(1, p), C(1, c), C(-1, c + d)],
                                  f"{K(p - d)}/{K(p)}/{K(c)}/{K(c + d)} iron condor")
                elif t == "1x2 call spread":
                    a = i0 + self.ri(-1, 1); b = a + o(); js = [a, b]
                    mk = lambda: ([C(1, a), C(-2, b)], f"{K(a)}/{K(b)} 1x2 call spread")
                elif t == "1x2 put spread":
                    a = i0 + self.ri(-1, 1); b = a - o(); js = [a, b]
                    mk = lambda: ([P(1, a), P(-2, b)], f"{K(a)}/{K(b)} 1x2 put spread")
                else:
                    p = i0 - o(); c = i0 + o(); up = self.rng.random() < 0.5; js = [p, c]
                    mk = lambda: ([C(1, c), P(-1, p)] if up else [P(1, p), C(-1, c)],
                                  f"{K(p)}/{K(c)} risk reversal, {'calls' if up else 'puts'} over")
                if ok(*js):
                    L, nm = mk()
                    return {"t": t, "nm": nm, "L": L}
            cand.remove(t)
        return {"t": "Straddle", "nm": f"{K(i0)} straddle", "L": [C(1, i0), P(1, i0)]}

    def val(self, L):
        th = d = sw = 0.0
        for l in L:
            q = self.q[key(l["cp"], l["K"])]
            th += l["r"] * q["p"]
            d += l["r"] * q["d"]
            sw += abs(l["r"]) * (q["a"] - q["b"])
        return {"th": th, "d": d, "sw": sw}

    # ------------------------------------------------------------------ rounds
    def start(self):
        if self.phase != "setup":
            raise GameError("The session has already started.")
        self.new_round()

    def next(self):
        if self.phase != "rev":
            raise GameError("Quote the current structure first.")
        self.new_round()

    def new_round(self):
        if self.round:
            had = self.has_book()
            g0 = self.greeks()
            t0 = self.total(g0)
            F0, v0 = self.F, self.atm
            self.step_market()
            self.mark()
            dF = self.F - F0
            dp = self.total() - t0
            dl = g0["d"] * dF * MULT
            gm = 0.5 * g0["g"] * dF * dF * MULT
            vg = g0["v"] * (self.atm - v0) * 100
            self.attr = {"dF": dF, "dv": (self.atm - v0) * 100, "dp": dp, "dl": dl, "gm": gm, "vg": vg,
                         "ot": dp - dl - gm - vg} if had else None
        else:
            self.attr = None
        g = self.gen()
        v = self.val(g["L"])
        self.cur = {**g, **v, "size": self.pick([25, 50, 100, 200]), "theo": v["th"]}
        self.round += 1
        self.phase = "quote"
        self.last = None

        # customer orders on the structures board: expire old ones, maybe show a new one
        self.news = []
        for o in self.tr:
            if o["ord"] and self.round >= o["ord"]["exp"]:
                od = o["ord"]
                o["res"] = f"The customer's {od['side']} of {f2(od['px'])} expired. Theo now {f2(self.val(o['L'])['th'])}."
                o["ord"] = None
        free = [o for o in self.tr if not o["ord"]]
        if free and self.rng.random() < 1 / 3:
            o = self.pick(free)
            v = self.val(o["L"])
            side = "bid" if self.rng.random() < 0.5 else "offer"
            z = -0.1 + 0.4 * self.gauss()
            px = rnd(v["th"] + z * v["sw"] if side == "bid" else v["th"] - z * v["sw"], TICK)
            o["ord"] = {"side": side, "px": px, "size": self.pick([25, 50, 100]), "exp": self.round + 2}
            o["res"] = ""
            self.news.append({"nm": o["nm"], "side": side})
        self.t0 = time.time()

    def quote(self, bid, ask, my_theo=None):
        if self.phase != "quote":
            raise GameError("There's no structure waiting for a quote.")
        try:
            b, a = float(bid), float(ask)
        except (TypeError, ValueError):
            raise GameError("Enter both a bid and an offer.")
        if not (math.isfinite(b) and math.isfinite(a)):
            raise GameError("Enter both a bid and an offer.")
        if b >= a:
            raise GameError("Your bid has to be below your offer.")
        mt = None
        if my_theo not in (None, ""):
            try:
                mt = float(my_theo)
            except (TypeError, ValueError):
                raise GameError("Your theo needs to be a number, or leave it blank.")
        s = self.cur
        h = {"kind": "quote", "r": self.round, "t": s["t"], "nm": s["nm"], "size": s["size"], "theo": s["theo"],
             "sec": time.time() - self.t0, "b": b, "a": a, "mt": mt, "side": None, "noise": False, "edge": 0.0}
        h["ins"] = b - 1e-9 <= s["theo"] <= a + 1e-9
        h["wr"] = (a - b) / s["sw"]
        cv = s["theo"] + self.gauss() * 0.12 * s["sw"]
        if b > cv:
            h["side"] = "buy"          # the customer sells to you at your bid
        elif a < cv:
            h["side"] = "sell"         # the customer buys from you at your offer
        else:
            wr = h["wr"]
            p = 0.6 if wr <= 0.5 else 0.05 if wr >= 1.5 else 0.6 - (wr - 0.5) * 0.55
            if self.rng.random() < p:
                h["side"] = "buy" if self.rng.random() < 0.5 else "sell"
                h["noise"] = True
        if h["side"] == "buy":
            h["edge"] = s["theo"] - b
        elif h["side"] == "sell":
            h["edge"] = a - s["theo"]
        h["pnl"] = h["edge"] * s["size"] * MULT
        h["sc"] = round(60 + 40 * clamp(1 - h["wr"], 0, 1)) if h["ins"] else 0
        if h["side"]:
            direction = 1 if h["side"] == "buy" else -1
            self._book_legs(s["L"], direction, s["size"], b if direction > 0 else a)

        row = next((o for o in self.tr if o["nm"] == s["nm"]), None)
        if not row:
            row = {"nm": s["nm"], "t": s["t"], "L": s["L"], "ord": None, "res": ""}
            self.tr.append(row)
        row.update(b=b, a=a, r=self.round)

        self.hist.insert(0, h)
        self.score += h["sc"]
        self.edge += h["pnl"]
        self.track.append({"r": self.round, "tot": self.total(), "edge": self.edge})
        self.phase = "rev"
        self.last = self._reveal(h)
        return self.last

    def _reveal(self, h):
        s = self.cur
        legs = []
        for l in s["L"]:
            k = key(l["cp"], l["K"])
            q = self.q[k]
            legs.append({"key": k, "label": f"{'+' if l['r'] > 0 else '−'}{abs(l['r'])} {l['K']} {'call' if l['cp'] == 'C' else 'put'}",
                         "b": q["b"], "a": q["a"], "vol": q["v"], "theo": q["p"], "contrib": l["r"] * q["p"]})
        parity = None
        if s["t"].startswith("Iron"):
            ks = sorted({l["K"] for l in s["L"]})
            c = lambda K: self.q[key("C", K)]["p"]
            eq = c(ks[0]) - 2 * c(ks[1]) + c(ks[2]) if len(ks) == 3 else c(ks[0]) - c(ks[1]) - c(ks[2]) + c(ks[3])
            parity = {"width": ks[1] - ks[0], "eq": eq, "kind": "fly" if len(ks) == 3 else "condor"}
        keep = ("b", "a", "mt", "ins", "wr", "side", "noise", "edge", "pnl", "sc", "sec")
        return {"theo": s["theo"], "size": s["size"], "sw": s["sw"], "d": s["d"], "legs": legs,
                "parity": parity, **{k: h[k] for k in keep}}

    # ------------------------------------------------------------------ trading
    def trade_option(self, k, side, clip):
        try:
            clip = int(clip)
        except (TypeError, ValueError):
            raise GameError("Set the clip to a whole number of lots.")
        if not 0 < clip <= 10000:
            raise GameError("Set the clip to a whole number of lots.")
        if k not in self.q or side not in ("b", "a"):
            raise GameError("Unknown option.")
        book = self.dp[k][side]
        if not book:
            raise GameError("That side is empty until the screen refreshes.")
        L = book[0]
        n = min(clip, L["n"])
        direction = 1 if side == "a" else -1
        th = self.q[k]["p"]
        edge = th - L["p"] if direction > 0 else L["p"] - th
        pnl = edge * n * MULT
        cp, K = split_key(k)
        name = f"{K} {'call' if cp == 'C' else 'put'}"
        self.pos[k] = self.pos.get(k, 0) + direction * n
        self.cash -= direction * n * L["p"]
        self.edge += pnl
        L["n"] -= n
        if not L["n"]:
            book.pop(0)
        fill = f"{'Bought' if direction > 0 else 'Sold'} {n} at {f2(L['p'])}"
        self.hist.insert(0, {"kind": "screen", "r": self.round, "t": "Screen", "nm": f"{name} (screen)",
                             "theo": th, "fill": fill, "pnl": pnl})
        msg = f"{fill} in the {name}. Edge {usd(pnl)}."
        if not L["n"]:
            nx = book[0] if book else None
            msg += (f" Level cleared; next {'offer' if side == 'a' else 'bid'} {f2(nx['p'])} for {nx['n']}." if nx
                    else " That side is empty until the screen refreshes.")
        return msg

    def trade_futures(self, direction, lots):
        try:
            n = int(lots)
        except (TypeError, ValueError):
            raise GameError("Enter a whole number of lots.")
        if not 0 < n <= 10000 or direction not in (1, -1):
            raise GameError("Enter a whole number of lots.")
        book = self.dp["F"]["a" if direction > 0 else "b"]
        rem, cost, lvls = n, 0.0, 0
        while rem > 0 and book:
            L = book[0]
            q = min(rem, L["n"])
            cost += q * L["p"]
            L["n"] -= q
            rem -= q
            lvls += 1
            if not L["n"]:
                book.pop(0)
        done = n - rem
        if not done:
            raise GameError("No futures left on that side until the screen refreshes next round.")
        avg = cost / done
        self.fn += direction * done
        self.cash -= direction * cost
        txt = f"{'Bought' if direction > 0 else 'Sold'} {done} at {f2(avg)}{' avg' if lvls > 1 else ''}"
        self.hist.insert(0, {"kind": "fut", "r": self.round, "t": "Futures",
                             "nm": f"{'Buy' if direction > 0 else 'Sell'} {done} futures", "theo": self.F, "fill": txt, "pnl": 0.0})
        return f"{txt}{f'; only {done} of {n} filled' if rem else ''}. Net futures {'+' if self.fn > 0 else ''}{self.fn}."

    def board_action(self, i, take):
        try:
            o = self.tr[int(i)]
        except (TypeError, ValueError, IndexError):
            raise GameError("Unknown structure.")
        if not o["ord"]:
            raise GameError("That order has gone.")
        od = o["ord"]
        v = self.val(o["L"])
        direction = -1 if od["side"] == "bid" else 1
        edge = v["th"] - od["px"] if direction > 0 else od["px"] - v["th"]
        pnl = edge * od["size"] * MULT
        if not take:
            o["res"] = (f"You passed on the {od['side']} of {f2(od['px'])}. Theo was {f2(v['th'])}, so "
                        f"{'selling' if od['side'] == 'bid' else 'buying'} {od['size']} would have made {usd(pnl)}.")
            o["ord"] = None
            return o["res"]
        self._book_legs(o["L"], direction, od["size"], od["px"])
        self.edge += pnl
        fill = f"{'Bought' if direction > 0 else 'Sold'} {od['size']} at {f2(od['px'])}"
        self.hist.insert(0, {"kind": "board", "r": self.round, "t": o["t"], "nm": f"{o['nm']} (customer {od['side']})",
                             "theo": v["th"], "fill": fill, "pnl": pnl})
        o["res"] = f"{fill}. Theo {f2(v['th'])}, edge {sg(edge)} × {od['size']} lots = {usd(pnl)}."
        o["ord"] = None
        return o["res"]

    # ------------------------------------------------------------------ state for the UI
    def state(self):
        F = self.F
        rows = []
        for K in self.ks:
            row = {"K": K}
            for cp in "CP":
                k = key(cp, K)
                q, dp = self.q[k], self.dp[k]
                row[cp] = {"b": dp["b"][0] if dp["b"] else None, "a": dp["a"][0] if dp["a"] else None,
                           "d": q["d"], "v": q["v"], "vg": q["vg"], "pos": self.pos.get(k, 0)}
            rows.append(row)
        fd = self.dp["F"]

        g = self.greeks()
        tot = self.total(g)

        cur = None
        if self.cur and self.phase in ("quote", "rev"):
            s = self.cur
            cg = {"d": 0.0, "g": 0.0, "v": 0.0, "t": 0.0}
            for l in s["L"]:
                q = self.q[key(l["cp"], l["K"])]
                cg["d"] += l["r"] * q["d"]; cg["g"] += l["r"] * q["g"]
                cg["v"] += l["r"] * q["vg"] * MULT; cg["t"] += l["r"] * q["th"] * MULT
            cur = {"t": s["t"], "nm": s["nm"], "size": s["size"], "legs": s["L"], "greeks": cg}

        positions = []
        if self.fn:
            positions.append({"name": "Futures", "lots": self.fn, "mark": F, "delta": float(self.fn), "vega": None})
        for k in sorted(self.keys(), key=lambda k: (split_key(k)[1], k)):
            cp, K = split_key(k)
            n = self.pos[k]
            p = self.prc(cp, K)
            positions.append({"name": f"{K} {'call' if cp == 'C' else 'put'}", "lots": n, "mark": p["p"],
                              "delta": n * p["d"], "vega": n * p["vg"] * MULT})

        risk_graph = None
        if self.has_book():
            hw = max(3.0, 2.5 * F * self.atm * math.sqrt(self.T))
            xs, today, expiry = [], [], []
            for i in range(81):
                X = F - hw + 2 * hw * i / 80
                a = self.fn * X + self.cash
                b = a
                for k in self.keys():
                    cp, K = split_key(k)
                    n = self.pos[k]
                    a += n * self.prc(cp, K, X)["p"]
                    b += n * max(0.0, X - K if cp == "C" else K - X)
                xs.append(X); today.append(a * MULT); expiry.append(b * MULT)
            risk_graph = {"xs": xs, "today": today, "expiry": expiry, "mark": F}

        quotes = [h for h in self.hist if h["kind"] == "quote"]
        by = {}
        for h in quotes:
            o = by.setdefault(h["t"], {"t": h["t"], "n": 0, "ins": 0, "err": 0.0, "pnl": 0.0, "tn": 0, "te": 0.0, "ts": 0.0})
            o["n"] += 1; o["pnl"] += h["pnl"]; o["ts"] += h["sec"]
            o["ins"] += 1 if h["ins"] else 0
            o["err"] += abs((h["b"] + h["a"]) / 2 - h["theo"])
            if h["mt"] is not None:
                o["tn"] += 1; o["te"] += abs(h["mt"] - h["theo"])
        stats = [{"t": o["t"], "n": o["n"], "insPct": round(100 * o["ins"] / o["n"]),
                  "theoErr": o["te"] / o["tn"] if o["tn"] else None, "midErr": o["err"] / o["n"],
                  "avgTime": o["ts"] / o["n"], "pnl": o["pnl"]} for o in sorted(by.values(), key=lambda o: -o["n"])]

        hist = []
        for h in self.hist[:20]:
            if h["kind"] == "quote":
                fill = (f"Bought {f2(h['b'])}" if h["side"] == "buy" else f"Sold {f2(h['a'])}" if h["side"] == "sell" else "No trade")
                hist.append({"r": h["r"], "nm": h["nm"], "market": f"{f2(h['b'])} / {f2(h['a'])}", "theo": h["theo"],
                             "fill": fill, "sec": h["sec"], "pnl": h["pnl"]})
            else:
                hist.append({"r": h["r"], "nm": h["nm"], "market": None, "theo": h["theo"], "fill": h["fill"],
                             "sec": None, "pnl": h["pnl"] if h["kind"] != "fut" else None})

        board = []
        order = sorted(range(len(self.tr)), key=lambda i: (not self.tr[i]["ord"], -self.tr[i]["r"]))
        for i in order[:25]:
            o = self.tr[i]
            od = o["ord"]
            board.append({"i": i, "nm": o["nm"], "legs": o["L"], "b": o["b"], "a": o["a"], "r": o["r"], "res": o["res"],
                          "ord": {"side": od["side"], "px": od["px"], "size": od["size"], "left": od["exp"] - self.round} if od else None})

        return {
            "phase": self.phase, "round": self.round, "score": self.score,
            "settings": {"nk": self.nk, "days": self.set_days, "vol": self.set_vol},
            "market": {"F": F, "prevF": self.prevF, "days": self.days, "atm": self.atm, "step": self.step,
                       "atmK": self.atm_k(), "rows": rows,
                       "fut": {"b": fd["b"][0] if fd["b"] else None, "a": fd["a"][0] if fd["a"] else None}},
            "cur": cur,
            "elapsed": (time.time() - self.t0) if self.phase == "quote" and self.t0 else None,
            "last": self.last if self.phase == "rev" else None,
            "risk": {"d": g["d"], "g": g["g"], "v": g["v"], "t": g["t"], "total": tot, "edge": self.edge,
                     "mtm": tot - self.edge, "hasBook": self.has_book()},
            "attr": self.attr,
            "positions": positions,
            "riskGraph": risk_graph,
            "track": self.track,
            "stats": stats,
            "hitRate": round(100 * sum(1 for h in quotes if h["ins"]) / len(quotes)) if quotes else None,
            "avgTime": sum(h["sec"] for h in quotes) / len(quotes) if quotes else None,
            "hist": hist,
            "board": board, "boardTotal": len(self.tr), "live": sum(1 for o in self.tr if o["ord"]),
            "news": self.news,
        }
