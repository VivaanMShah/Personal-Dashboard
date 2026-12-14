"""Options thesis card: "I think NVDA goes to 160 by March" -> what the options market prices for that.

From one yfinance option chain (delayed quotes, cached 10 min):
    expected move   the at-the-money straddle (call mid + put mid) for the expiry, as $ and %
    implied vol     solved from the ATM mids (Black-Scholes, r from [invest] risk_free, default 4%)
    odds            risk-neutral chance the stock finishes above/below your target: N(d2) with the IV nearest your strike
    distribution    lognormal density with that IV, for the chart
    contracts       the call/put nearest your target: bid/ask/mid, break-even, open interest

Information only, not advice. Nothing is ordered.
"""
import math
import time
from datetime import date, datetime, timedelta

_cache: dict = {}
TTL = 600


def _N(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def bs_price(S, K, T, r, sig, call=True):
    if T <= 0 or sig <= 0:
        return max(0.0, (S - K) if call else (K - S))
    d1 = (math.log(S / K) + (r + sig * sig / 2) * T) / (sig * math.sqrt(T))
    d2 = d1 - sig * math.sqrt(T)
    return S * _N(d1) - K * math.exp(-r * T) * _N(d2) if call else K * math.exp(-r * T) * _N(-d2) - S * _N(-d1)


def implied_vol(price, S, K, T, r, call=True):
    """Bisection; None when the price is outside what any vol can give."""
    if not price or price <= 0 or T <= 0:
        return None
    lo, hi = 1e-4, 5.0
    if not bs_price(S, K, T, r, lo, call) <= price <= bs_price(S, K, T, r, hi, call):
        return None
    for _ in range(80):
        mid = (lo + hi) / 2
        if bs_price(S, K, T, r, mid, call) > price:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def prob_above(S, K, T, r, sig):
    if T <= 0 or sig <= 0:
        return 1.0 if S > K else 0.0
    d2 = (math.log(S / K) + (r - sig * sig / 2) * T) / (sig * math.sqrt(T))
    return _N(d2)


def _mid(row):
    b, a, last = row.get("bid") or 0, row.get("ask") or 0, row.get("lastPrice") or 0
    return (b + a) / 2 if b > 0 and a > 0 else last or None


def _chain(sym, expiry):
    k = (sym, expiry)
    if k in _cache and time.time() - _cache[k][0] < TTL:
        return _cache[k][1]
    import yfinance as yf
    t = yf.Ticker(sym)
    ch = t.option_chain(expiry)
    spot = None
    try:
        spot = float(t.fast_info["last_price"])
    except Exception:
        h = t.history(period="5d")
        spot = float(h["Close"].iloc[-1]) if len(h) else None
    data = {"spot": spot, "calls": ch.calls.fillna(0).to_dict("records"), "puts": ch.puts.fillna(0).to_dict("records"), "at": datetime.now().isoformat(timespec="minutes")}
    _cache[k] = (time.time(), data)
    return data


def expiries(sym: str) -> list[str]:
    k = (sym, "_exp")
    if k in _cache and time.time() - _cache[k][0] < TTL:
        return _cache[k][1]
    import yfinance as yf
    e = list(yf.Ticker(sym).options or [])
    _cache[k] = (time.time(), e)
    return e


def pick_expiry(exps: list[str], by: str | None) -> str:
    if not exps:
        raise ValueError("no listed options for this symbol")
    target = date.fromisoformat(by) if by else date.today() + timedelta(days=30)  # no date: about a month out
    after = [e for e in exps if date.fromisoformat(e) >= target]
    return after[0] if after else exps[-1]


def thesis(sym: str, target: float, by: str | None = None, r: float = 0.04, today: date | None = None, chain=None) -> dict:
    from ..market_lists import clean_symbol
    sym = clean_symbol(sym)
    if not sym or not target or target <= 0:
        raise ValueError("need a symbol and a target price")
    exps = expiries(sym) if chain is None else [chain["expiry"]]
    exp = pick_expiry(exps, by)
    c = chain or _chain(sym, exp)
    S = c["spot"]
    if not S:
        raise ValueError("no price for this symbol")
    T = max((date.fromisoformat(exp) - (today or date.today())).days, 0.5) / 365
    calls, puts = c["calls"], c["puts"]
    if not calls or not puts:
        raise ValueError("empty option chain")
    near = lambda rows, k: min(rows, key=lambda x: abs(x["strike"] - k))
    ac, ap = near(calls, S), near(puts, S)
    straddle = (_mid(ac) or 0) + (_mid(ap) or 0)
    iv_atm = implied_vol(_mid(ac), S, ac["strike"], T, r, True) or ac.get("impliedVolatility") or 0.0
    up = target >= S
    tc = near(calls if up else puts, target)
    iv_t = implied_vol(_mid(tc), S, tc["strike"], T, r, up) or tc.get("impliedVolatility") or iv_atm
    p_above = prob_above(S, target, T, r, iv_t)
    # lognormal density for the chart, +-3 sd
    sd = iv_atm * math.sqrt(T) if iv_atm else 0.3
    mu = math.log(S) + (r - iv_atm ** 2 / 2) * T
    lo, hi = S * math.exp(-3 * sd), S * math.exp(3 * sd)
    pts = []
    for i in range(61):
        x = lo + (hi - lo) * i / 60
        y = math.exp(-((math.log(x) - mu) ** 2) / (2 * sd * sd)) / (x * sd * math.sqrt(2 * math.pi)) if sd else 0
        pts.append([round(x, 2), y])
    m = max(y for _, y in pts) or 1
    pts = [[x, round(y / m, 4)] for x, y in pts]
    mid = _mid(tc)
    return {
        "symbol": sym, "spot": round(S, 2), "target": target, "expiry": exp, "days": round(T * 365), "quote_at": c["at"],
        "expected_move": round(straddle, 2), "expected_move_pct": round(straddle / S * 100, 1),
        "range": [round(S - straddle, 2), round(S + straddle, 2)],
        "iv_atm": round(iv_atm * 100, 1), "iv_target": round(iv_t * 100, 1),
        "prob_above": round(p_above * 100, 1), "prob_below": round((1 - p_above) * 100, 1),
        "needed_pct": round((target / S - 1) * 100, 1), "needed_vs_move": round(abs(target - S) / straddle, 2) if straddle else None,
        "contract": {"type": "call" if up else "put", "strike": tc["strike"], "bid": tc.get("bid"), "ask": tc.get("ask"), "mid": round(mid, 2) if mid else None,
                     "breakeven": round(tc["strike"] + mid, 2) if mid and up else round(tc["strike"] - mid, 2) if mid else None,
                     "open_interest": int(tc.get("openInterest") or 0), "volume": int(tc.get("volume") or 0)},
        "curve": pts, "note": "Risk-neutral odds from delayed option prices, not a forecast. Information only, not advice.",
    }
