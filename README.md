# Options market-making drill

A practice tool for pricing option structures in your head and making two-way markets, like a junior options trader on a futures desk.

A futures two-way market sits across the top, with a strike ladder of call and put bids and offers underneath. Each round a customer asks for a market in a structure: straddles, strangles, call and put flies, iron flies, condors, call and put spreads, 1x2s and risk reversals. You price it and quote a bid and an offer. The customer may trade with you, and every fill goes into a book that's marked to market as the futures move.

All prices are simulated. This is a training game, not a trading system.

## What's in it

- **Header:** days to expiry, ATM vol, round, score, theo-inside rate and average time. Under it, a P&L breakdown (edge at trade and mark-to-market) and, after each futures move, a line splitting the book's P&L change into delta, gamma, vega and the rest.
- **Futures:** quoted above the ladder with the screen size and the last move. Buy or sell a clip at a time; large orders fill across three levels of depth.
- **Strike ladder:** whole-number strikes, evenly spaced so the outermost sit near 10Δ and 90Δ, and fixed for the session. It shows:
  - a header with the futures bid/offer and last move, one **Clip** box (default 5 lots, remembered) that sets the size for both futures Buy/Sell and ladder clicks, and a **Book** strip: delta, gamma, vega (in points and dollars per vol point), theta and P&L. Delta and vega turn amber, tagged with the limit, when they're outside the coach's hedge band or the $2,500 vega limit.
  - bid and offer with size, three levels deep. Click a bid to sell or an offer to buy, a clip at a time.
  - your own **theo** for every call and put. A dashed box means the futures have moved since you marked it. **Update OTM theos** (in the amber bar above the ladder after a move) moves your out-of-the-money marks by exactly how far theo has moved and clears the in-the-money ones, which you fill by put-call parity (the box turns green when it matches your other mark at that strike).
  - your position next to each strike.
  - vol, delta and vega, which you can hide with a toggle.
- **Layout:** the ladder with the structures board under it on the left, and the current request on the right. The two columns fill one screen height and scroll inside: the board under the ladder, and the request panel with its quote box pinned to the bottom. After you quote, the panel scrolls to the reveal. Below 960px wide everything stacks at its natural height.
- **The request panel:** the structure's legs, an optional box for your combo theo, and your bid and offer.
  - A **Show combo greeks** button gives delta, gamma, vega (in futures points per vol point) and theta, per lot and for the full size.
  - A stopwatch times each round. When the futures have moved, a separate **Re-mark** timer runs first, until every strike you had marked is current again (updated, and any parity box green). The round's quote timer starts after that. Re-mark times appear in the reveal, the activity log (an asterisk means you quoted before finishing) and the drill summary.
- **The reveal:** theo, your theo error, how your mid compares with theo, the customer's decision, your edge, and a leg-by-leg breakdown against your own marks. Iron flies and condors include a parity check.
- **Structures board:** a table of every structure you've quoted, with your last market and live customer orders first. From time to time another customer bids or offers one of them, and you can trade with them or pass. Each order shows the futures level it was priced on. After a futures move most customers are slow, so their orders stay on the old market until the next round: a chance to pick off stale prices. The drill summary counts how many worthwhile stale orders you took.
- **Book section:** a risk graph (P&L against the futures price, today and at expiry), a positions table and a chart of P&L by round.
- **Coach:** reviews every decision *after* you make it, so it never gives away theo.
  - **Quotes:** whether theo was inside, how far your mid was off, your width against the screen, what your market was worth against the drill's customer next to the best centred market, whether you should have leaned your market given your book, your worst-marked leg and repeated biases by structure type.
  - **Board orders:** the edge, how taking it changes your book, and a verdict such as good take, fair pass or missed edge.
  - **Screen and futures trades:** whether a trade was a hedge, an unneeded hedge, an overshoot or added risk.
  - **Book check:** your delta against a band of ±20 futures (wider when long gamma, narrower when short) and your vega against $2,500 per vol point, with the futures or option trade that brings each back inside. After each futures move it says whether the delta you carried was worth hedging.
- **What is the client after?** A card on each request, in key words: what a buyer and a seller of the structure are betting on, the buyer's greeks per lot and a payoff chart. The premium and breakevens appear only after you quote. Board orders say which side the customer is on and give their breakevens at their price.
- **Stats:** for each structure type, how often theo was inside your market, your average theo error and mid error, your average time and your P&L. Plus a recent activity log.
- **Track record:** under the stats, a chart and table of your sessions in this browser (the last 100): date, settings, score, average quote time, average re-mark time and theo-inside %, with your fastest average quote for each setting. A drill is saved when you finish it; an unlimited session once you've quoted 5 structures, and it keeps updating as you go. The Drill complete screen compares your average quote time with your fastest at the same settings and your last 5 sessions.
- **Futures moves and drill length:** the futures move every 3 to 10 rounds (default 3). A drill is a whole number of those blocks, so the total-rounds list only offers multiples of the move interval (for every 3 rounds: 6, 9, 12 … 60), or unlimited, and the drill always ends just before the next move. After the last round, **Finish drill** shows a summary (score, theo-inside %, average time, P&L, coach verdicts and your weakest structure type) your best score for that length and move interval, and how your average quote time compares with your track record, all kept in your browser. The open book is marked where it stands.
- **New session** (top right, beside a summary of the current drill's settings): choose 1–5 strikes either side of ATM, how often the futures move, the total rounds, and optionally the days to expiry and ATM vol. You then mark your ladder before pressing **Start pricing**.

## Running it

You need Python 3.9 or newer.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Then open <http://127.0.0.1:5000>. Set the `PORT` environment variable to use a different port.

Run the tests with:

```bash
python -m unittest -v
```

## How it fits together

```
app.py              Flask server: serves static/ and the JSON API
engine/pricing.py   Black-76 (zero rates), greeks, rounding and formatting helpers
engine/game.py      the game: market, vol surface, strikes, depth, structures, customers,
                    your book, the structures board and all the stats
engine/coach.py     the coach: reviews, structure intent and the book check (reads the game, never changes it)
static/index.html   page markup
static/style.css    styles (light and dark)
static/app.js       renders the state from the API and sends your actions
tests/              unit tests for the pricing and the game logic
```

The backend owns all the pricing and game state; the browser only renders it. The one exception is your theo marks on the ladder, which stay in the browser because they're your own numbers. Each browser gets its own game, held in memory and keyed by a signed session cookie. Restarting the server starts everyone afresh.

### API

All endpoints return `{"state": {...}}`. In a fixed-length drill, `/api/next` after the last structure finishes the drill: the phase becomes `done`, `state.summary` holds the results and trading is closed. Trades also return a `msg`, and errors come back as `{"error": "..."}` with status 400.

| Method | Path | Body |
|---|---|---|
| GET | `/api/state` | |
| POST | `/api/session` | `{"nk": 1-5, "days": 1-365 or null, "vol": 5-100 or null, "move": 3-10 (default 3), "rounds": a multiple of move up to 500, or null}` |
| POST | `/api/start` | |
| POST | `/api/quote` | `{"bid": 1.20, "ask": 1.35, "theo": 1.28 or null, "remark": {"sec": 6.2, "done": true} or null}` |
| POST | `/api/next` | |
| POST | `/api/trade/option` | `{"key": "C100", "side": "b" or "a", "clip": 10}` |
| POST | `/api/trade/futures` | `{"dir": 1 or -1, "lots": 20}` |
| POST | `/api/board` | `{"i": 3, "take": true}` |
| POST | `/api/theo-change` | `{"items": [{"key": "C100", "F": 99.875, "atm": 0.21}]}`: returns `changes`, how far each theo has moved since then |

### The model

- **Pricing:** Black-76 on the futures with zero rates, so C − P = F − K. A point is worth $50 per lot for both futures and options.
- **Vol surface:** ATM vol × (1 + skew·x + curvature·x²), where x is log-moneyness in standard deviations. It's flat beyond ±3.5 standard deviations and moves with the futures (sticky moneyness).
- **Screen markets:** about 0.8 vol points wide, at least one 0.05 tick, and always around theo.
- **Between rounds:** the futures take a random step with a gentle pull back to their starting level, and ATM vol drifts slightly. Days to expiry stay fixed.

## Deploying

`python app.py` uses Flask's development server, which is fine on your own machine. To share it, run it under a production server such as gunicorn (`pip install gunicorn`, then `gunicorn -w 1 app:app`), and set a `SECRET_KEY` environment variable so sessions survive restarts. Keep it to **one worker**: games are held in that process's memory.
