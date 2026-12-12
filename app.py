"""Flask server for the options market-making drill.

Serves the static frontend and a small JSON API. Each browser gets its own game,
held in memory and keyed by a signed session cookie.
"""
import os
import threading
import time
import uuid
from collections import OrderedDict

from flask import Flask, jsonify, request, session

from engine import Game, GameError

app = Flask(__name__, static_folder="static", static_url_path="")
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(24)

MAX_GAMES = 500
_games: "OrderedDict[str, Game]" = OrderedDict()
_lock = threading.Lock()


def _game() -> Game:
    sid = session.get("sid")
    with _lock:
        if not sid or sid not in _games:
            sid = uuid.uuid4().hex
            session["sid"] = sid
            _games[sid] = Game()
            while len(_games) > MAX_GAMES:
                _games.popitem(last=False)
        _games.move_to_end(sid)
        return _games[sid]


def _ok(g: Game, **extra):
    return jsonify(state=g.state(), **extra)


@app.errorhandler(GameError)
def _game_error(e):
    return jsonify(error=str(e)), 400


@app.get("/")
def index():
    return app.send_static_file("index.html")


@app.get("/api/state")
def state():
    return _ok(_game())


@app.post("/api/session")
def new_session():
    body = request.get_json(silent=True) or {}
    g = _game()

    def opt(name, cast):
        v = body.get(name)
        if v in (None, ""):
            return None
        try:
            return cast(v)
        except (TypeError, ValueError):
            raise GameError(f"{name} must be a number.")

    g.new_session(opt("nk", int) or 3, opt("days", int), opt("vol", float), opt("rounds", int), opt("move", int) or 3)
    return _ok(g)


@app.post("/api/start")
def start():
    g = _game()
    g.start()
    return _ok(g)


@app.post("/api/next")
def next_round():
    g = _game()
    g.next()
    return _ok(g)


@app.post("/api/quote")
def quote():
    body = request.get_json(silent=True) or {}
    g = _game()
    g.quote(body.get("bid"), body.get("ask"), body.get("theo"), body.get("remark"))
    return _ok(g)


@app.post("/api/trade/option")
def trade_option():
    body = request.get_json(silent=True) or {}
    g = _game()
    msg = g.trade_option(body.get("key"), body.get("side"), body.get("clip"))
    return _ok(g, msg=msg)


@app.post("/api/trade/futures")
def trade_futures():
    body = request.get_json(silent=True) or {}
    g = _game()
    try:
        direction = int(body.get("dir"))
    except (TypeError, ValueError):
        raise GameError("Unknown side.")
    msg = g.trade_futures(direction, body.get("lots"))
    return _ok(g, msg=msg)


@app.post("/api/theo-change")
def theo_change():
    body = request.get_json(silent=True) or {}
    g = _game()
    return _ok(g, changes=g.theo_change(body.get("items")))


@app.post("/api/board")
def board():
    body = request.get_json(silent=True) or {}
    g = _game()
    msg = g.board_action(body.get("i"), bool(body.get("take")))
    return _ok(g, msg=msg)


@app.get("/api/health")
def health():
    return jsonify(ok=True, games=len(_games), time=time.time())


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="127.0.0.1", port=port, debug=bool(os.environ.get("FLASK_DEBUG")))
