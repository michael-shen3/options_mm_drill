"""The coach: reviews each decision after you make it, explains what a structure is for,
and checks the book against fixed risk limits.

Everything here reads the game's state and never changes it. Reviews come back as
{"verdict": "good" | "ok" | "bad", "title": str, "points": [{"tone": ..., "text": ...}]},
where a point's tone is good, warn, bad, info or act (something to do next).
"""
import math

from .pricing import MULT, TICK, FUT_TICK, ncdf, f2, sg, usd

DELTA_BAND = 20.0     # futures: hedge when book delta leaves ±this (wider when long gamma, narrower when short)
VEGA_LIMIT = 2500.0   # dollars per vol point
CUST_NOISE = 0.12     # the customer values a structure at theo + N(0, 1) × this × the legs' screen width


def p_uninformed(wr):
    """Chance the customer trades anyway when your market brackets their value, by width ratio."""
    return 0.6 if wr <= 0.5 else 0.05 if wr >= 1.5 else 0.6 - (wr - 0.5) * 0.55


def dol(x):
    return f"${abs(round(x)):,}"


def pt(tone, text):
    return {"tone": tone, "text": text}


def verdict(points, titles):
    tones = {p["tone"] for p in points}
    v = "bad" if "bad" in tones else "ok" if "warn" in tones else "good"
    return v, titles[v]


# ---------------------------------------------------------------------- risk measures
def risk(d, v):
    """Book risk as a multiple of the limits: 1.0 means one limit is fully used."""
    return math.hypot(d / DELTA_BAND, v / VEGA_LIMIT)


def band(g, gamma):
    """Delta band in futures. Long gamma widens it (moves partly hedge you); short gamma narrows it."""
    shift = abs(gamma) * g.move_sd()
    return min(2 * DELTA_BAND, DELTA_BAND + shift) if gamma > 0 else max(5.0, DELTA_BAND - shift)


def book_txt(d, v):
    return f"delta {sg(d, 1)}, vega {usd(v)}"


def hedge_cost(d):
    """Half the futures spread on the lots needed to flatten d."""
    return abs(round(d)) * FUT_TICK / 2 * MULT


# ---------------------------------------------------------------------- what a structure is for
def payoff(L, X):
    return sum(l["r"] * max(0.0, X - l["K"] if l["cp"] == "C" else l["K"] - X) for l in L)


def _views(t, L):
    """(buyer, seller): the view each side is taking, in key words."""
    ks = sorted({l["K"] for l in L})
    lk = [l["K"] for l in L if l["r"] > 0]
    sk = [l["K"] for l in L if l["r"] < 0]
    C = sorted(l["K"] for l in L if l["cp"] == "C")
    P = sorted(l["K"] for l in L if l["cp"] == "P")
    if t == "Call spread":
        a, b = lk[0], sk[0]
        return (f"Bullish to {b} · capped upside · cheaper than the {a} call",
                f"Neutral/bearish, below {a} · sells upside")
    if t == "Put spread":
        a, b = lk[0], sk[0]
        return (f"Bearish to {b} · downside hedge · cheaper than the {a} put",
                f"Neutral/bullish, above {a} · collects premium")
    if t == "Straddle":
        k = ks[0]
        return ("Big move either way · long vol · pays θ",
                f"Pinned near {k} · short vol · collects θ")
    if t == "Strangle":
        p, c = P[0], C[0]
        return (f"Move outside {p}–{c} · cheap long vol",
                f"Range {p}–{c} · short both tails")
    if t in ("Call fly", "Put fly"):
        lo, m, hi = ks
        return (f"Pin at {m} · pays up to {m - lo} pts · limited risk",
                f"Away from {m} · or taking profit")
    if t == "Iron fly":
        lo, m, hi = ks
        return (f"Long {m} straddle, short wings · move away from {m} · capped at {m - lo} pts",
                f"Pinned at {m} · short vol · wings cap the loss")
    if t in ("Call condor", "Put condor"):
        k0, k1, k2, k3 = ks
        return (f"Finish {k1}–{k2} · pays up to {k1 - k0} pts · limited risk",
                f"Breakout outside {k0}–{k3} · or taking profit")
    if t == "Iron condor":
        k0, k1, k2, k3 = ks
        return (f"Long {k1}/{k2} strangle, short wings · move outside {k1}–{k2} · capped at {k1 - k0} pts",
                f"Range {k1}–{k2} · short vol · tails capped")
    if t == "1x2 call spread":
        a, b = lk[0], sk[0]
        far = 2 * b - a
        return (f"Mildly bullish, target {b} · cheap or credit · naked above {far}",
                f"Call backspread · big rally past {far} · long upside vol")
    if t == "1x2 put spread":
        a, b = lk[0], sk[0]
        far = 2 * b - a
        return (f"Mildly bearish, target {b} · cheap or credit · naked below {far}",
                f"Put backspread · crash hedge below {far}")
    # risk reversal
    p, c = P[0], C[0]
    bull = f"Bullish · long {c} call, short {p} put · sells put skew"
    bear = f"Bearish / collar · long {p} put, short {c} call · pays put skew"
    if any(l["cp"] == "C" and l["r"] > 0 for l in L):
        return bull, bear
    return bear, bull


def _signature(cg):
    """The buyer's greeks per lot, in key words. Vega is in futures points per vol point."""
    v, th, d = cg["v"] / MULT, cg["t"], cg["d"]
    vol = "Long vol" if v > 0.01 else "Short vol" if v < -0.01 else "Flat vol"
    tt = "pays θ" if th < -0.25 else "collects θ" if th > 0.25 else "little θ"
    return f"{vol} (vega {sg(v, 3)} pts) · {tt} · Δ {sg(d * 100, 0)}"


def _shape(L):
    """Expiry payoff of one lot of the structure as listed, before premium: kinks, tails and range."""
    ks = sorted({l["K"] for l in L})
    up = sum(l["r"] for l in L if l["cp"] == "C")      # slope above the top strike
    dn = sum(l["r"] for l in L if l["cp"] == "P")      # payoff grows by this per point as the futures fall below the bottom strike
    vals = [payoff(L, K) for K in ks]
    return ks, up, dn, vals


def _breakevens(L, price):
    ks, up, _, _ = _shape(L)
    pts = [0.0] + [float(K) for K in ks]
    f = [payoff(L, X) - price for X in pts]
    out = []
    for i in range(len(pts) - 1):
        a, b = f[i], f[i + 1]
        if a == 0 and b == 0:
            continue
        if a == 0 and i > 0:
            out.append(pts[i])
        elif a * b < 0:
            out.append(pts[i] + (pts[i + 1] - pts[i]) * a / (a - b))
    if f[-1] == 0 and len(pts) > 1:
        out.append(pts[-1])
    if up and -f[-1] / up > 0:
        out.append(pts[-1] - f[-1] / up)
    return sorted({round(x, 2) for x in out if x > 0})


def _payoff_txt(L, price):
    """The buyer's expiry payoff per lot in key words: before premium while quoting, after it once there's a price."""
    ks, up, dn, vals = _shape(L)
    hi, lo = max(vals), min(vals)
    if up > 0 or dn > 0:
        hi = None
    if up < 0 or dn < 0:
        lo = None
    p = price or 0.0
    # where an unlimited tail starts: the strike for gains, the point the payoff crosses zero for losses
    lo_at = ks[0] - max(0.0, vals[0] - p) / abs(dn) if dn else None
    hi_at = ks[-1] + max(0.0, vals[-1] - p) / abs(up) if up else None
    def where(sgn):
        a = (dn * sgn > 0) and (ks[0] if sgn > 0 else lo_at)
        b = (up * sgn > 0) and (ks[-1] if sgn > 0 else hi_at)
        if a is not False and b is not False:
            return f"either side of {fk(a)}" if a == b else f"below {fk(a)} and above {fk(b)}"
        return f"below {fk(a)}" if a is not False else f"above {fk(b)}"
    if price is None:
        top = f"up to {f2(hi)}" if hi is not None else f"unlimited {where(1)}"
        bot = (("never below 0" if abs(lo) < 1e-9 else f"at least {f2(lo)}") if lo is not None
               else f"unlimited loss {where(-1)}")
        return f"Before premium: {top} · {bot}"
    gain = f"Max gain {f2(hi - p)}" if hi is not None else f"Unlimited gain {where(1)}"
    loss = f"max loss {f2(p - lo)}" if lo is not None else f"unlimited loss {where(-1)}"
    return f"{gain} · {loss}"


def fk(x):
    """A futures level without trailing zeros: 105, 105.35, 86.875."""
    return f"{x:.3f}".rstrip("0").rstrip(".")


def intent(g, t, L, size, price=None, cust=None):
    """What a structure is for. price=None hides the premium (so nothing leaks theo).
    cust is the customer's side on a board order ('bid' means they buy it), or None for a two-way request."""
    buyer, seller = _views(t, L)
    cg = g.combo_greeks(L)
    if cust == "bid":
        who = f"Bids {f2(price)} → buyer's view"
    elif cust == "offer":
        who = f"Offers {f2(price)} → seller's view"
    else:
        who = "Two-way: either side"
    be = _breakevens(L, price) if price is not None else []
    ks = sorted({l["K"] for l in L})
    span = max(2 * g.step, (ks[-1] - ks[0]) * 0.6)
    lo, hi = max(0.5, ks[0] - span), ks[-1] + span
    xs = sorted({lo + (hi - lo) * i / 60 for i in range(61)} | {float(K) for K in ks if lo <= K <= hi})
    p = price or 0.0
    ys = [(payoff(L, X) - p) * size * MULT for X in xs]
    return {"who": who, "buyer": buyer, "seller": seller, "sig": _signature(cg),
            "pay": _payoff_txt(L, price), "be": be, "net": price is not None,
            "chart": {"xs": xs, "ys": ys, "mark": g.F}}


# ---------------------------------------------------------------------- quotes
def ev_quote(th, sw, b, a):
    """Expected edge per lot of a market against this drill's customer."""
    s = CUST_NOISE * sw
    pb = ncdf((b - th) / s)            # customer sells to you at your bid
    pa = 1.0 - ncdf((a - th) / s)      # customer buys from you at your offer
    pu = p_uninformed((a - b) / sw) * max(0.0, 1.0 - pb - pa) / 2
    return (pb + pu) * (th - b) + (pa + pu) * (a - th)


def best_quote(th, sw):
    """The best market centred on theo (to the nearest tick) against this drill's customer.
    Off-centre markets can score a hair better against this customer, but only by noise-level amounts."""
    best = None
    for w in range(1, min(240, int(math.ceil(3 * sw / TICK)) + 2)):
        b = math.floor((th - w * TICK / 2) / TICK + 0.5) * TICK
        a = b + w * TICK
        e = ev_quote(th, sw, b, a)
        if best is None or e > best[2] + 1e-12:
            best = (b, a, e)
    return best


def judge_quote(g, s, h, before):
    """Review a quote. s is the structure, h the quote record (already in g.hist), before the book's greeks pre-fill."""
    th, sw, b, a, n = s["theo"], s["sw"], h["b"], h["a"], s["size"]
    off = (a + b) / 2 - th
    ticks = round(abs(off) / TICK)
    pts = []

    if h["ins"]:
        pts.append(pt("good", f"Theo {f2(th)} is inside your market."))
    else:
        through = b - th if b > th else th - a
        side = "bid" if b > th else "offer"
        pts.append(pt("bad", f"Theo {f2(th)} is outside your market: your {side} is {f2(through)} through it, "
                             f"so any informed customer trades with you at a loss."))

    if ticks == 0:
        pts.append(pt("good", "Your mid is on theo."))
    elif abs(off) <= max(TICK, 0.15 * sw) + 1e-9:
        pts.append(pt("good", f"Your mid is {ticks} tick{'s' if ticks > 1 else ''} {'above' if off > 0 else 'below'} theo, "
                              f"close enough for this width."))
    elif h["ins"]:
        pts.append(pt("warn", f"Your mid is {ticks} ticks {'above' if off > 0 else 'below'} theo "
                              f"({round(100 * abs(off) / sw)}% of the legs' screen width). "
                              f"Look at the leg breakdown for where the error came from."))

    wr = h["wr"]
    if wr > 1.2:
        pts.append(pt("warn", f"Your width of {f2(a - b)} is {round(100 * wr)}% of the legs' screen width ({f2(sw)}). "
                              f"Wider than the screen adds up to, so you rarely trade and score little."))
    elif wr < 0.25:
        pts.append(pt("info", f"Very tight: {round(100 * wr)}% of the legs' screen width. The score likes it, "
                              f"but you earn little per lot."))
    else:
        pts.append(pt("info", f"Your width is {round(100 * wr)}% of the legs' screen width ({f2(sw)})."))

    ev = ev_quote(th, sw, b, a)
    bb, ba, be = best_quote(th, sw)
    txt = (f"Against this drill's customer your market was worth {usd(ev * n * MULT)} on average for {n} lots. "
           f"The best centred market was {f2(bb)} / {f2(ba)}, worth {usd(be * n * MULT)}.")
    if ev < 0:
        pts.append(pt("bad", txt + " Yours loses money on average."))
    elif be > 0 and ev < 0.5 * be:
        pts.append(pt("warn", txt + " You left more than half of it on the table."))
    else:
        pts.append(pt("good", txt))

    # inventory: should you have leaned your market?
    cg = g.combo_greeks(s["L"])
    D, V = before["d"], before["v"]
    r0 = risk(D, V)
    rb = risk(D + cg["d"] * n, V + cg["v"] * n)
    rs = risk(D - cg["d"] * n, V - cg["v"] * n)
    if r0 >= 0.5 and abs(rb - rs) > 0.25:
        want = "sell" if rs < rb else "buy"
        lean = "lower" if want == "sell" else "higher"
        why = (f"Your book was {book_txt(D, V)}, and {'selling' if want == 'sell' else 'buying'} this structure "
               f"would have cut that risk.")
        right = off <= -TICK / 2 if want == "sell" else off >= TICK / 2
        wrong = off >= TICK / 2 if want == "sell" else off <= -TICK / 2
        if right:
            pts.append(pt("good", why + f" You leaned {lean}, which makes that trade more likely. Good."))
        elif wrong:
            pts.append(pt("warn", why + f" You leaned the other way, inviting the trade that adds risk. "
                                        f"Shade 1–2 ticks {lean} next time."))
        else:
            pts.append(pt("info", why + f" You could have shaded your market 1–2 ticks {lean}."))

    same = [x for x in g.hist if x["kind"] == "quote" and x["t"] == s["t"]][:5]
    if len(same) >= 3:
        offs = [(x["b"] + x["a"]) / 2 - x["theo"] for x in same]
        m = sum(offs) / len(offs)
        if abs(m) >= TICK and (all(o > 0 for o in offs) or all(o < 0 for o in offs)):
            pts.append(pt("warn", f"Pattern: your last {len(same)} {s['t'].lower()} mids averaged {sg(m)} against theo. "
                                  f"You tend to price these too {'high' if m > 0 else 'low'}."))

    if h["side"]:
        af = g.greeks()
        bd = band(g, af["g"])
        if abs(af["d"]) > bd:
            pts.append(pt("act", f"Your book delta is now {sg(af['d'], 1)}, outside the ±{f2(bd, 0)} band: "
                                 f"{'sell' if af['d'] > 0 else 'buy'} {abs(round(af['d']))} futures to flatten it "
                                 f"(about {dol(hedge_cost(af['d']))} of spread)."))
        if abs(af["v"]) > VEGA_LIMIT:
            pts.append(pt("act", f"Book vega is now {usd(af['v'])} per vol point, over the {dol(VEGA_LIMIT)} limit. "
                                 f"The book check shows an option hedge."))

    v, title = verdict([p for p in pts if p["tone"] != "act"],
                       {"good": "Good quote", "ok": "Decent quote, with something to fix", "bad": "Bad quote"})
    return {"kind": "quote", "verdict": v, "title": title, "points": pts,
            "ev": ev * n * MULT, "best": {"b": bb, "a": ba, "ev": be * n * MULT}}


# ---------------------------------------------------------------------- board orders
def judge_board(g, o, od, took, before):
    """Review taking or passing a customer's board order. Call before booking it; before is the book's greeks."""
    th = g.val(o["L"])["th"]
    n, px = od["size"], od["px"]
    direction = -1 if od["side"] == "bid" else 1          # you sell into a bid, buy an offer
    edge = th - px if direction > 0 else px - th
    pnl = edge * n * MULT
    cg = g.combo_greeks(o["L"])
    D1, V1 = before["d"] + direction * cg["d"] * n, before["v"] + direction * cg["v"] * n
    r0, r1 = risk(before["d"], before["v"]), risk(D1, V1)
    act = "selling" if direction < 0 else "buying"
    pts = [pt("info", f"Theo was {f2(th)}, so {act} {n} at {f2(px)} was worth {sg(edge)} a lot, {usd(pnl)} in all."),
           pt("info", f"Taking it moves your book from {book_txt(before['d'], before['v'])} to {book_txt(D1, V1)}.")]
    cuts = r0 > 0.5 and r1 < r0 * 0.7
    adds = r1 > max(1.0, r0 + 0.3)
    stale = bool(od.get("stale"))
    if stale:
        then = px - od["th0"] if direction < 0 else od["th0"] - px
        shift = edge - then
        pts.append(pt("info", f"Stale order: priced with futures at {fk(od['refF'])}, now {fk(g.F)}. Theo has moved "
                              f"{sg(th - od['th0'])} since, worth {sg(shift)} a lot to you. The customer's own price was "
                              f"{sg(then)} off theo when they set it."))
    if took:
        if edge >= 0:
            pts.append(pt("good", "Positive edge" + (", and it cut your risk too." if cuts else ".")))
            if adds:
                pts.append(pt("act", "It pushed your book past its limits: check the hedges in the book check."))
            titles = "Good pick-off" if stale else "Good take"
        elif cuts:
            pts.append(pt("warn", f"Negative edge, but it cut your risk a lot: you paid {dol(pnl)} for a hedge. "
                                  f"That's a fair trade if the screen would have cost more."))
            titles = "Fair take: you paid to cut risk"
        else:
            pts.append(pt("bad", "Negative edge and it didn't reduce your risk. Passing was free."
                                 + (" The move went against this stale price: staleness works both ways." if stale else "")))
            titles = "Bad take"
    else:
        if edge <= 0:
            pts.append(pt("good", f"Passing saved you {dol(pnl)}." if edge < 0 else "No edge either way: passing is fine."))
            titles = "Good pass"
        elif adds:
            pts.append(pt("warn", f"You passed on {usd(pnl)} of edge, but taking it would have pushed your book past its "
                                  f"limits. A defensible pass."))
            titles = "Fair pass"
        else:
            pts.append(pt("bad", f"You passed on {usd(pnl)} of edge" + (" that would also have cut your risk." if cuts else ".")))
            titles = "Missed stale edge" if stale else "Missed edge"
    v, _ = verdict([p for p in pts if p["tone"] != "act"], {"good": "", "ok": "", "bad": ""})
    return {"kind": "board", "verdict": v, "title": f"{titles}: {o['nm']}", "points": pts}


# ---------------------------------------------------------------------- screen and futures trades
def judge_screen(g, name, direction, n, px, th, before):
    """Review a screen option trade; the book has already been updated."""
    af = g.greeks()
    edge = (th - px if direction > 0 else px - th) * n * MULT
    r0, r1 = risk(before["d"], before["v"]), risk(af["d"], af["v"])
    move = f"Your book went from {book_txt(before['d'], before['v'])} to {book_txt(af['d'], af['v'])}."
    pts = [pt("info", f"{'Bought' if direction > 0 else 'Sold'} {n} {name} at {f2(px)} against theo {f2(th)}: "
                      f"{usd(edge)} of edge. Screen trades always cost the half-spread."), pt("info", move)]
    if r1 < r0 - 0.05:
        if r0 > 1:
            pts.append(pt("good", "A hedge: your book was over its limits and this brought the risk down."))
        else:
            pts.append(pt("warn", "It reduced risk, but your book was inside its limits. You paid spread for a hedge you didn't need yet."))
    elif r1 > r0 + 0.05:
        pts.append(pt("bad", "You paid the spread and added risk. Trade the screen to hedge, not to take positions: "
                             "the screen is always centred on theo, so there's no edge to buy."))
    else:
        pts.append(pt("info", "Your risk barely changed."))
    bd = band(g, af["g"])
    if abs(af["d"]) > bd:
        pts.append(pt("act", f"Delta is now {sg(af['d'], 1)}, outside ±{f2(bd, 0)}: "
                             f"{'sell' if af['d'] > 0 else 'buy'} {abs(round(af['d']))} futures to flatten it."))
    v, _ = verdict([p for p in pts if p["tone"] != "act"], {"good": "", "ok": "", "bad": ""})
    title = {"good": "Good hedge", "ok": "Unneeded hedge" if r1 < r0 - 0.05 else "Neutral trade", "bad": "Risk added for no edge"}[v]
    return {"kind": "screen", "verdict": v, "title": f"{title}: {name}", "points": pts}


def judge_futures(g, direction, n, avg, before):
    """Review a futures trade; the book has already been updated."""
    af = g.greeks()
    D0, D1 = before["d"], af["d"]
    bd = band(g, before["g"])
    cost = direction * (avg - g.F) * n * MULT
    pts = [pt("info", f"{'Bought' if direction > 0 else 'Sold'} {n} futures at {f2(avg)}: {dol(cost)} of spread against the mid. "
                      f"Delta {sg(D0, 1)} → {sg(D1, 1)}; the band is ±{f2(bd, 0)}.")]
    flipped = D0 * D1 < 0
    if abs(D1) < abs(D0) - 1e-9:
        if abs(D0) <= bd:
            pts.append(pt("warn", "Your delta was already inside the band. Hedging this early pays spread for little risk reduction."))
            title = "Early hedge"
        elif abs(D1) <= bd:
            pts.append(pt("good", "Delta back inside the band."))
            title = "Good hedge"
        elif flipped:
            pts.append(pt("warn", f"You overshot: your delta flipped to {sg(D1, 1)}, still outside the band. "
                                  f"{'Buy' if D1 < 0 else 'Sell'} {abs(round(D1))} back."))
            title = "Overshot"
        else:
            pts.append(pt("warn", f"Delta is lower but still outside the band. "
                                  f"{'Sell' if D1 > 0 else 'Buy'} {abs(round(D1))} more to flatten it."))
            title = "Partial hedge"
    elif abs(D1) <= bd:
        pts.append(pt("warn", "Still inside the band. That's a view, not a hedge, which is fine if you mean it."))
        title = "Small view"
    else:
        pts.append(pt("bad", f"That added delta: {sg(D1, 1)} is outside ±{f2(bd, 0)}. Unless you mean to take a view, "
                             f"trade the other way."))
        title = "Delta added"
    v, _ = verdict(pts, {"good": "", "ok": "", "bad": ""})
    return {"kind": "futures", "verdict": v, "title": title, "points": pts}


# ---------------------------------------------------------------------- the book
def option_hedge(g, V, D=0.0):
    """The screen option that cuts vega towards half the limit for the least cost per dollar of vega,
    within the depth the screen shows. Cost is its edge plus the futures spread to undo any delta it adds;
    options you can close count as a little cheaper."""
    sell = V > 0
    need = abs(V) - VEGA_LIMIT / 2
    best = None
    for K in g.ks:
        for cp in "CP":
            k = f"{cp}{K}"
            q, lv = g.q[k], g.dp[k]["b" if sell else "a"]
            vg = q["vg"] * MULT
            if not lv or vg < 1:
                continue
            want = max(1, math.ceil(need / vg))
            n, cost = 0, 0.0
            for L in lv:                     # walk the levels this side shows
                take = min(want - n, L["n"])
                cost += take * ((q["p"] - L["p"]) if sell else (L["p"] - q["p"]))
                n += take
                if n >= want:
                    break
            pos = g.pos.get(k, 0)
            offset = pos > 0 if sell else pos < 0
            dd = (-1 if sell else 1) * n * q["d"]
            extra = max(0.0, abs(D + dd) - abs(D)) * FUT_TICK / 2 * MULT   # futures spread to undo any delta it adds
            per = (max(cost, 0.0) * MULT + extra) / (n * vg) * (0.85 if offset else 1.0)
            per *= 1 + 0.5 * (1 - n / want)     # a strike that can't fill the whole hedge counts as dearer
            cand = (per, k, K, cp, lv[0]["p"], cost, vg, offset, q["d"], n, want)
            if best is None or per < best[0] - 1e-12:
                best = cand
    if not best:
        return None
    _, k, K, cp, px, cost, vg, offset, d, n, want = best
    short = n < want
    direction = -1 if sell else 1
    return {"key": k, "name": f"{K} {'call' if cp == 'C' else 'put'}", "side": "Sell" if sell else "Buy", "lots": n,
            "px": px, "cost": cost * MULT, "dv": direction * n * vg, "dd": direction * n * d, "offset": offset,
            "short": short}


def book_check(g, gk):
    """Where the book stands against its limits, and what to trade if it's outside them."""
    if not g.has_book():
        return None
    D, G, V = gk["d"], gk["g"], gk["v"]
    bd = band(g, G)
    sf, sv = g.move_sd(), g.vol_sd()
    pts = []
    why = ("widened by your long gamma: moves partly hedge you" if G * sf > 0.5
           else "narrowed by your short gamma: moves push your delta further out" if G * sf < -0.5 else "")
    if abs(D) > bd:
        pts.append(pt("act", f"{'Sell' if D > 0 else 'Buy'} {abs(round(D))} futures. Your delta of {sg(D, 1)} is outside "
                             f"the ±{f2(bd, 0)} band{f' ({why})' if why else ''}. A typical move is worth ±{dol(abs(D) * sf * MULT)} "
                             f"on it; flattening costs about {dol(hedge_cost(D))} of spread."))
    else:
        pts.append(pt("good", f"Delta {sg(D, 1)} is inside the ±{f2(bd, 0)} band{f' ({why})' if why else ''}. "
                              f"A typical move is worth ±{dol(abs(D) * sf * MULT)} on it, not worth paying spread for."))
    if abs(V) > VEGA_LIMIT:
        h = option_hedge(g, V, D)
        txt = f"Vega {usd(V)} per vol point is over the {dol(VEGA_LIMIT)} limit (a typical vol move is ±{dol(abs(V) * sv)})."
        if h:
            txt += (f" {h['side']} {h['lots']} {h['name']} from {f2(h['px'])}"
                    f"{', closing part of your position,' if h['offset'] else ''} to bring vega to about {usd(V + h['dv'])}. "
                    f"It costs about {dol(h['cost'])} of edge and changes delta by {sg(h['dd'], 1)}, so trade futures afterwards. "
                    f"Each click fills from the top level only. With one expiry, vega and gamma move together, "
                    f"so this cuts gamma in proportion too.")
            if h["short"]:
                txt += " That's all the screen shows on this strike; the levels refill next round."
        pts.append(pt("act", txt))
        opt = h
    else:
        pts.append(pt("good", f"Vega {usd(V)} per vol point is inside the {dol(VEGA_LIMIT)} limit "
                              f"(a typical vol move is ±{dol(abs(V) * sv)})."))
        opt = None
    return {"points": pts, "band": bd, "vegaLimit": VEGA_LIMIT, "dOut": abs(D) > bd, "vOut": abs(V) > VEGA_LIMIT,
            "opt": opt}


def move_review(g, g0, dl):
    """After a futures move: was the delta you carried into it worth hedging?"""
    D = g0["d"]
    if abs(D) < 1:
        return None
    bd = band(g, g0["g"])
    if abs(dl) < 1:
        return pt("info", f"The futures didn't move, so your {sg(D, 1)} delta cost nothing this time.")
    if abs(D) > bd:
        tone = "bad" if dl < 0 else "warn"
        return pt(tone, f"You carried {sg(D, 1)} delta into this move, outside the ±{f2(bd, 0)} band. It "
                        f"{'cost' if dl < 0 else 'made'} you {dol(dl)}; hedging would have cost about {dol(hedge_cost(D))}."
                        + (" Lucky this time." if dl >= 0 else ""))
    return pt("info", f"Your {sg(D, 1)} delta was inside the band; its {usd(dl)} this move is the noise the band accepts.")
