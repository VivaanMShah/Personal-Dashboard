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
import random
from datetime import datetime

from . import store

FILE = "signals.json"
OPS = ("<", ">", "<=", ">=", "crosses_above", "crosses_below")
INDICATORS = ("close", "open", "high", "low", "volume", "sma20", "sma50", "sma200", "ema12", "ema26", "rsi14", "ret1", "ret5", "ret20",
              "vol20", "hi52", "lo52", "dist_hi52", "vol_ratio")
BENCH = "SPY"


def validate(rule: dict) -> dict:
    from ..market_lists import clean_symbol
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
    up, dn = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean(), (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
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
        last = -10 ** 9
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
                trades.append({"symbol": s, "date": idx[i].strftime("%Y-%m-%d"), "ret": round(float(r), 2), "bench": round(float(br), 2) if br is not None else None})
    rng = random.Random(seed)
    base = []
    for s, i in rng.sample(cands, min(len(cands), max(len(trades), 1) * 20)) if cands else []:
        c = data[s]["Close"].values
        base.append((c[i + hold] / c[i] - 1) * 100)
    st = lambda xs: {"n": len(xs), "avg": round(sum(xs) / len(xs), 2) if xs else None,
                     "win": round(sum(x > 0 for x in xs) / len(xs) * 100, 1) if xs else None}
    rets = [float(t["ret"]) for t in trades]
    base = [float(x) for x in base]
    excess = [float(t["ret"] - t["bench"]) for t in trades if t["bench"] is not None]
    return {"rule": rule, "symbols": [s for s in syms if s in data], "trades": trades[-200:], "signal": st(rets), "baseline": st(base),
            "vs_bench": st(excess), "edge_vs_random": round(st(rets)["avg"] - st(base)["avg"], 2) if rets and base else None,
            "asof": datetime.now().isoformat(timespec="minutes"),
            "note": "Past signals on ~3 years of daily data. Small samples lie; compare against the random baseline. Paper only."}


def default_symbols() -> list[str]:
    from .. import holdings
    try:
        held = [p["symbol"] for p in holdings.load().get("positions", []) if p.get("symbol")]
    except Exception:
        held = []
    return [s for s in held if s != BENCH][:15] or ["NVDA", "AAPL", "MSFT"]


# ---------------- saved + live ----------------
def _load():
    d = store.read(FILE, {})
    d.setdefault("rules", [])
    return d


def rules() -> list[dict]:
    return _load()["rules"]


def save(rule: dict, bt: dict | None = None) -> dict:
    r = validate(rule)
    with store.lock():
        d = _load()
        old = next((x for x in d["rules"] if x["name"] == r["name"]), None)
        rec = {**(old or {"created": datetime.now().isoformat(timespec="seconds"), "fired": []}), **r, "live": bool(rule.get("live", True))}
        if bt:
            rec["backtest"] = {k: bt[k] for k in ("signal", "baseline", "vs_bench", "edge_vs_random", "asof")}
        d["rules"] = [x for x in d["rules"] if x["name"] != r["name"]] + [rec]
        store.write(FILE, d)
    return rec


def delete(name: str) -> bool:
    with store.lock():
        d = _load()
        n = len(d["rules"])
        d["rules"] = [x for x in d["rules"] if x["name"] != name]
        store.write(FILE, d)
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
    with store.lock():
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
                    x = {"symbol": s, "date": day, "price": round(float(f["close"].iloc[-1]), 2),
                         "bench": round(float(data[BENCH]["Close"].iloc[-1]), 2) if BENCH in data else None}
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
        store.write(FILE, d)
    if notify and fired:
        from ..alerts import routines
        for x in fired[:5]:
            routines.push({"kind": "ideas", "key": f"sig|{x['rule']}|{x['symbol']}|{x['date']}", "title": f"Signal: {x['rule']} on {x['symbol']}",
                           "message": f"{x['symbol']} at ${x['price']} matched your rule (as of {x['date']} close). Paper only."}, now=now)
    return fired


def live_stats(r: dict) -> dict:
    done = [x for x in r.get("fired", []) if "ret" in x]
    ex = [x["ret"] - x["bench_ret"] for x in done if "bench_ret" in x]
    return {"fired": len(r.get("fired", [])), "scored": len(done), "avg": round(sum(x["ret"] for x in done) / len(done), 2) if done else None,
            "vs_bench": round(sum(ex) / len(ex), 2) if ex else None}
