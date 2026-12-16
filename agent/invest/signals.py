"""Personal signal lab: write a rule, backtest it on your own tickers, then let it run live and see if it holds up.

A rule is data, never code:
    {"name": "RSI dip in uptrend", "when": [{"a": "rsi14", "op": "<", "b": 30}, {"a": "close", "op": ">", "b": "sma200"}],
     "hold": 10, "symbols": ["NVDA", "RKLB"]}
    a / b      an indicator name (below) or a number
    op         < > <= >= crosses_above crosses_below
    hold       trading days to hold after the signal (exit at close)

Indicators (daily closes): close, open, high, low, volume, sma20, sma50, sma200, ema12, ema26, rsi14, ret1, ret5, ret20 (%),
vol20 (20d stdev of daily % moves), hi52 / lo52, dist_hi52 (% below the 52-week high), vol_ratio (volume / 20d avg).

Backtest: every signal day on 3 years of history -> return over `hold` days, vs SPY over the same days, vs a random-entry
baseline on the same symbols (same count, same hold, seeded). Live: data/signals.json; the invest loop checks once a day after the
close and alerts when one fires, and fired signals are scored after `hold` days. Paper only.
"""

import math
import random
import time
from datetime import date, datetime, timedelta

from . import market

# ---- Personal signal lab: write a rule, backtest it on your own tickers, then let it run live and see if it holds up.
FILE = "signals.json"
OPS = ("<", ">", "<=", ">=", "crosses_above", "crosses_below")
INDICATORS = (
    "close",
    "open",
    "high",
    "low",
    "volume",
    "sma20",
    "sma50",
    "sma200",
    "ema12",
    "ema26",
    "rsi14",
    "ret1",
    "ret5",
    "ret20",
    "vol20",
    "hi52",
    "lo52",
    "dist_hi52",
    "vol_ratio",
)
BENCH = "SPY"


def validate(rule: dict) -> dict:
    from ..markets import clean_symbol

    name = str(rule.get("name") or "").strip()[:80]
    conds = rule.get("when") or []
    if not name or not conds or len(conds) > 6:
        raise ValueError("a rule needs a name and 1-6 conditions")
    out = []
    for c in conds:
        a, op, b = c.get("a"), c.get("op"), c.get("b")
        if a not in INDICATORS or op not in OPS:
            raise ValueError(f"bad condition: {a} {op} {b}")
        if isinstance(b, str) and b not in INDICATORS:
            try:
                b = float(b)
            except ValueError:
                raise ValueError(f"bad right side: {b}")
        elif not isinstance(b, (int, float, str)):
            raise ValueError("right side must be a number or an indicator")
        out.append({"a": a, "op": op, "b": b})
    hold = int(rule.get("hold") or 10)
    if not 1 <= hold <= 120:
        raise ValueError("hold is 1-120 trading days")
    syms = [s for s in (clean_symbol(x) for x in (rule.get("symbols") or [])) if s][:25]
    return {"name": name, "when": out, "hold": hold, "symbols": syms}


# ---------------- indicators ----------------
def frame(df):
    """Add indicator columns to an OHLCV DataFrame (yfinance history)."""
    c = df["Close"]
    d = df.copy()
    d["close"], d["open"], d["high"], d["low"], d["volume"] = c, df["Open"], df["High"], df["Low"], df["Volume"]
    for n in (20, 50, 200):
        d[f"sma{n}"] = c.rolling(n).mean()
    d["ema12"], d["ema26"] = c.ewm(span=12, adjust=False).mean(), c.ewm(span=26, adjust=False).mean()
    delta = c.diff()
    up, dn = (
        delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean(),
        (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean(),
    )
    d["rsi14"] = 100 - 100 / (1 + up / dn.replace(0, 1e-9))
    for n in (1, 5, 20):
        d[f"ret{n}"] = c.pct_change(n) * 100
    d["vol20"] = c.pct_change().rolling(20).std() * 100
    d["hi52"], d["lo52"] = c.rolling(252, min_periods=60).max(), c.rolling(252, min_periods=60).min()
    d["dist_hi52"] = (1 - c / d["hi52"]) * 100
    d["vol_ratio"] = df["Volume"] / df["Volume"].rolling(20).mean()
    return d


def _side(d, x):
    return d[x] if isinstance(x, str) else x


def mask(d, when):
    m = None
    for c in when:
        a, b = d[c["a"]], _side(d, c["b"])
        op = c["op"]
        if op in ("crosses_above", "crosses_below"):
            pa, pb = a.shift(1), (b.shift(1) if hasattr(b, "shift") else b)
            x = (a > b) & (pa <= pb) if op == "crosses_above" else (a < b) & (pa >= pb)
        else:
            x = {"<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]
        m = x if m is None else (m & x)
    return m.fillna(False)


def _history(symbols, period="3y"):
    import yfinance as yf

    out = {}
    for s in symbols:
        try:
            h = yf.Ticker(s).history(period=period, auto_adjust=True)
            if len(h) > 60:
                h.index = h.index.tz_localize(None)
                out[s] = h
        except Exception:
            pass
    return out


def backtest(rule: dict, data: dict | None = None, seed: int = 7) -> dict:
    rule = validate(rule)
    syms = rule["symbols"] or default_symbols()
    data = data if data is not None else _history(set(syms) | {BENCH})
    bench = data.get(BENCH)
    hold = rule["hold"]
    trades, cands = [], []
    for s in syms:
        if s not in data:
            continue
        d = frame(data[s])
        m = mask(d, rule["when"]).values
        closes = d["close"].values
        idx = d.index
        last = -(10**9)
        for i in range(len(d) - hold):
            cands.append((s, i))
            if m[i] and i - last >= hold:  # no overlapping trades per symbol
                last = i
                r = (closes[i + hold] / closes[i] - 1) * 100
                br = None
                if bench is not None:
                    b = bench["Close"]
                    try:
                        b0, b1 = b.asof(idx[i]), b.asof(idx[i + hold])
                        br = (b1 / b0 - 1) * 100
                    except Exception:
                        pass
                trades.append(
                    {
                        "symbol": s,
                        "date": idx[i].strftime("%Y-%m-%d"),
                        "ret": round(float(r), 2),
                        "bench": round(float(br), 2) if br is not None else None,
                    }
                )
    rng = random.Random(seed)
    base = []
    for s, i in rng.sample(cands, min(len(cands), max(len(trades), 1) * 20)) if cands else []:
        c = data[s]["Close"].values
        base.append((c[i + hold] / c[i] - 1) * 100)
    st = lambda xs: {
        "n": len(xs),
        "avg": round(sum(xs) / len(xs), 2) if xs else None,
        "win": round(sum(x > 0 for x in xs) / len(xs) * 100, 1) if xs else None,
    }
    rets = [float(t["ret"]) for t in trades]
    base = [float(x) for x in base]
    excess = [float(t["ret"] - t["bench"]) for t in trades if t["bench"] is not None]
    return {
        "rule": rule,
        "symbols": [s for s in syms if s in data],
        "trades": trades[-200:],
        "signal": st(rets),
        "baseline": st(base),
        "vs_bench": st(excess),
        "edge_vs_random": round(st(rets)["avg"] - st(base)["avg"], 2) if rets and base else None,
        "asof": datetime.now().isoformat(timespec="minutes"),
        "note": "Past signals on ~3 years of daily data. Small samples lie; compare against the random baseline. Paper only.",
    }


def default_symbols() -> list[str]:
    from .. import markets

    try:
        held = [p["symbol"] for p in markets.load_holdings().get("positions", []) if p.get("symbol")]
    except Exception:
        held = []
    return [s for s in held if s != BENCH][:15] or ["NVDA", "AAPL", "MSFT"]


# ---------------- saved + live ----------------
def _load():
    d = market.read(FILE, {})
    d.setdefault("rules", [])
    return d


def rules() -> list[dict]:
    return _load()["rules"]


def save(rule: dict, bt: dict | None = None) -> dict:
    r = validate(rule)
    with market.lock():
        d = _load()
        old = next((x for x in d["rules"] if x["name"] == r["name"]), None)
        rec = {
            **(old or {"created": datetime.now().isoformat(timespec="seconds"), "fired": []}),
            **r,
            "live": bool(rule.get("live", True)),
        }
        if bt:
            rec["backtest"] = {k: bt[k] for k in ("signal", "baseline", "vs_bench", "edge_vs_random", "asof")}
        d["rules"] = [x for x in d["rules"] if x["name"] != r["name"]] + [rec]
        market.write(FILE, d)
    return rec


def delete(name: str) -> bool:
    with market.lock():
        d = _load()
        n = len(d["rules"])
        d["rules"] = [x for x in d["rules"] if x["name"] != name]
        market.write(FILE, d)
    return len(d["rules"]) < n


def run_live(now: datetime | None = None, data: dict | None = None, notify=True) -> list[dict]:
    """Once a day after the close: record new firings and score old ones once their hold is over."""
    now = now or datetime.now()
    rs = [r for r in rules() if r.get("live")]
    if not rs:
        return []
    syms = set().union(*[set(r["symbols"] or default_symbols()) for r in rs]) | {BENCH}
    data = data if data is not None else _history(syms, "2y")
    fired = []
    with market.lock():
        d = _load()
        for r in d["rules"]:
            if not r.get("live"):
                continue
            for s in r["symbols"] or default_symbols():
                if s not in data:
                    continue
                f = frame(data[s])
                day = f.index[-1].strftime("%Y-%m-%d")
                if mask(f, r["when"]).iloc[-1] and not any(x["symbol"] == s and x["date"] == day for x in r["fired"]):
                    x = {
                        "symbol": s,
                        "date": day,
                        "price": round(float(f["close"].iloc[-1]), 2),
                        "bench": round(float(data[BENCH]["Close"].iloc[-1]), 2) if BENCH in data else None,
                    }
                    r["fired"].append(x)
                    fired.append({**x, "rule": r["name"]})
            for x in r["fired"]:  # score after `hold` trading days
                if "ret" in x or x["symbol"] not in data:
                    continue
                c = data[x["symbol"]]["Close"]
                after = c[c.index > x["date"]]
                if len(after) >= r["hold"]:
                    x["ret"] = round((float(after.iloc[r["hold"] - 1]) / x["price"] - 1) * 100, 2)
                    if x.get("bench") and BENCH in data:
                        b = data[BENCH]["Close"]
                        ba = b[b.index > x["date"]]
                        if len(ba) >= r["hold"]:
                            x["bench_ret"] = round((float(ba.iloc[r["hold"] - 1]) / x["bench"] - 1) * 100, 2)
            r["fired"] = r["fired"][-200:]
        d["last_run"] = now.isoformat(timespec="seconds")
        market.write(FILE, d)
    if notify and fired:
        from .. import alerts

        for x in fired[:5]:
            alerts.push(
                {
                    "kind": "ideas",
                    "key": f"sig|{x['rule']}|{x['symbol']}|{x['date']}",
                    "title": f"Signal: {x['rule']} on {x['symbol']}",
                    "message": f"{x['symbol']} at ${x['price']} matched your rule (as of {x['date']} close). Paper only.",
                },
                now=now,
            )
    return fired


def live_stats(r: dict) -> dict:
    done = [x for x in r.get("fired", []) if "ret" in x]
    ex = [x["ret"] - x["bench_ret"] for x in done if "bench_ret" in x]
    return {
        "fired": len(r.get("fired", [])),
        "scored": len(done),
        "avg": round(sum(x["ret"] for x in done) / len(done), 2) if done else None,
        "vs_bench": round(sum(ex) / len(ex), 2) if ex else None,
    }


# ---- Options thesis card: "I think NVDA goes to 160 by March" -> what the options market prices for that.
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
    data = {
        "spot": spot,
        "calls": ch.calls.fillna(0).to_dict("records"),
        "puts": ch.puts.fillna(0).to_dict("records"),
        "at": datetime.now().isoformat(timespec="minutes"),
    }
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


def thesis(
    sym: str, target: float, by: str | None = None, r: float = 0.04, today: date | None = None, chain=None
) -> dict:
    from ..markets import clean_symbol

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
    mu = math.log(S) + (r - iv_atm**2 / 2) * T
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
        "symbol": sym,
        "spot": round(S, 2),
        "target": target,
        "expiry": exp,
        "days": round(T * 365),
        "quote_at": c["at"],
        "expected_move": round(straddle, 2),
        "expected_move_pct": round(straddle / S * 100, 1),
        "range": [round(S - straddle, 2), round(S + straddle, 2)],
        "iv_atm": round(iv_atm * 100, 1),
        "iv_target": round(iv_t * 100, 1),
        "prob_above": round(p_above * 100, 1),
        "prob_below": round((1 - p_above) * 100, 1),
        "needed_pct": round((target / S - 1) * 100, 1),
        "needed_vs_move": round(abs(target - S) / straddle, 2) if straddle else None,
        "contract": {
            "type": "call" if up else "put",
            "strike": tc["strike"],
            "bid": tc.get("bid"),
            "ask": tc.get("ask"),
            "mid": round(mid, 2) if mid else None,
            "breakeven": round(tc["strike"] + mid, 2) if mid and up else round(tc["strike"] - mid, 2) if mid else None,
            "open_interest": int(tc.get("openInterest") or 0),
            "volume": int(tc.get("volume") or 0),
        },
        "curve": pts,
        "note": "Risk-neutral odds from delayed option prices, not a forecast. Information only, not advice.",
    }
