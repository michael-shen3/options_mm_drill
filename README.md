# Options market-making drill

A practice tool for pricing option structures in your head and making two-way markets, like a junior options trader on a futures desk.

A futures two-way market sits across the top, with a strike ladder of call and put bids and offers underneath. Each round a customer asks for a market in a structure: straddles, strangles, call and put flies, iron flies, condors, call and put spreads, 1x2s and risk reversals. You price it and quote a bid and an offer. The customer may trade with you, and every fill goes into a book that's marked to market as the futures move.

All prices are simulated. This is a training game, not a trading system.

## What's in it

- **Futures bar and ticket:** bid/offer with size and three levels of depth. Buy or sell any number of lots, and large orders fill across the levels.
- **Strike ladder:** whole-number strikes, evenly spaced so the outermost sit near 10Δ and 90Δ, and fixed for the session. It shows:
  - bid and offer with size, three levels deep. Click a bid to sell or an offer to buy, a clip at a time.
  - your own **theo** for every call and put. A dashed box means the futures have moved since you marked it.
  - your position next to each strike.
  - vol, delta and vega, which you can hide with a toggle.
- **The request panel:** the structure's legs, an optional box for your combo theo, and your bid and offer.
  - A **Show combo greeks** button gives delta, gamma, vega and theta, per lot and for the full size.
  - A stopwatch times each round.
- **The reveal:** theo, your theo error, how your mid compares with theo, the customer's decision, your edge, and a leg-by-leg breakdown against your own marks. Iron flies and condors include a parity check.
- **Structures board:** every structure you've quoted, with your last market. From time to time another customer bids or offers one of them, and you can trade with them or pass.
- **Risk strip:** book delta (in futures), gamma, vega (in points per vol point) and theta.
  - P&L is split into the edge you captured when trading and the mark-to-market since.
  - After each futures move, a line breaks your P&L change into delta, gamma, vega and the rest.
- **Book section:** a risk graph (P&L against the futures price, today and at expiry), a positions table and a chart of P&L by round.
- **Stats:** for each structure type, how often theo was inside your market, your average theo error and mid error, your average time and your P&L. Plus a recent activity log.
- **New session:** choose 1–5 strikes either side of ATM, and optionally the days to expiry and ATM vol. You then mark your ladder before pressing **Start pricing**.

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
static/index.html   page markup
static/style.css    styles (light and dark)
static/app.js       renders the state from the API and sends your actions
tests/              unit tests for the pricing and the game logic
```

The backend owns all the pricing and game state; the browser only renders it. The one exception is your theo marks on the ladder, which stay in the browser because they're your own numbers. Each browser gets its own game, held in memory and keyed by a signed session cookie. Restarting the server starts everyone afresh.

### API

All endpoints return `{"state": {...}}`. Trades also return a `msg`, and errors come back as `{"error": "..."}` with status 400.

| Method | Path | Body |
|---|---|---|
| GET | `/api/state` | |
| POST | `/api/session` | `{"nk": 1-5, "days": 1-365 or null, "vol": 5-100 or null}` |
| POST | `/api/start` | |
| POST | `/api/quote` | `{"bid": 1.20, "ask": 1.35, "theo": 1.28 or null}` |
| POST | `/api/next` | |
| POST | `/api/trade/option` | `{"key": "C100", "side": "b" or "a", "clip": 10}` |
| POST | `/api/trade/futures` | `{"dir": 1 or -1, "lots": 20}` |
| POST | `/api/board` | `{"i": 3, "take": true}` |

### The model

- **Pricing:** Black-76 on the futures with zero rates, so C − P = F − K. A point is worth $50 per lot for both futures and options.
- **Vol surface:** ATM vol × (1 + skew·x + curvature·x²), where x is log-moneyness in standard deviations. It's flat beyond ±3.5 standard deviations and moves with the futures (sticky moneyness).
- **Screen markets:** about 0.8 vol points wide, at least one 0.05 tick, and always around theo.
- **Between rounds:** the futures take a random step with a gentle pull back to their starting level, and ATM vol drifts slightly. Days to expiry stay fixed.

## Deploying

`python app.py` uses Flask's development server, which is fine on your own machine. To share it, run it under a production server such as gunicorn (`pip install gunicorn`, then `gunicorn -w 1 app:app`), and set a `SECRET_KEY` environment variable so sessions survive restarts. Keep it to **one worker**: games are held in that process's memory.
