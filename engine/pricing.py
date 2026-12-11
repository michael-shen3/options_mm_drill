"""Black-76 pricing for options on futures (zero rates) and small numeric helpers."""
import math

MULT = 50        # dollars per point, per lot, for both futures and options
TICK = 0.05      # option price tick
FUT_TICK = 0.25  # futures price tick


def ncdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def npdf(x: float) -> float:
    return math.exp(-x * x / 2.0) / math.sqrt(2.0 * math.pi)


def b76(F: float, K: float, T: float, v: float, cp: str) -> dict:
    """Black-76 with r = 0, so put-call parity is C - P = F - K.

    Returns price p, delta d, gamma g (delta per 1 point), vega vg (price per 1 vol point)
    and theta th (price per calendar day).
    """
    rT = math.sqrt(T)
    sq = v * rT
    d1 = math.log(F / K) / sq + sq / 2.0
    c = F * ncdf(d1) - K * ncdf(d1 - sq)
    g = npdf(d1)
    call = cp == "C"
    return {
        "p": c if call else c - F + K,
        "d": ncdf(d1) if call else ncdf(d1) - 1.0,
        "g": g / (F * sq),
        "vg": F * g * rT / 100.0,
        "th": -F * g * v / (2.0 * rT) / 365.0,
    }


def rnd(x: float, t: float) -> float:
    """Round to a multiple of t, halves away from zero (like JavaScript's Math.round for positives)."""
    return math.floor(x / t + 0.5) * t


def clamp(x: float, a: float, b: float) -> float:
    return min(b, max(a, x))


def f2(x: float, d: int = 2) -> str:
    """Format to d decimals without printing -0.00."""
    if abs(x) < 0.5 * 10 ** -d:
        x = 0.0
    return f"{x:.{d}f}"


def sg(x: float, d: int = 2) -> str:
    return ("+" if x >= 0.5 * 10 ** -d else "") + f2(x, d)


def usd(x: float) -> str:
    x = round(x)
    sign = "−" if x < 0 else "+" if x > 0 else ""
    return f"{sign}${abs(x):,}"
