"""Trade-idea tracker with a paper scorecard. Ideas are research to judge, never orders: nothing here trades.

An idea (data/trade_ideas.json): symbol, direction (long/short), thesis, optional entry level + rule
("above"/"below": wait for the price to get there), stop (what proves it wrong), target, review date,
source (you / hermes) and links. Without an entry it opens on paper at today's price.

check() runs every few minutes: watching -> open when the entry triggers; open -> stopped / target when the
price crosses them; a review date that passes sends one reminder. Each change can alert ("ideas" kind).
scorecard() = how the closed ideas did on paper (win rate, average return), plus the open ones so far.
"""

from datetime import date, datetime

import pandas as pd

from . import market

# ---- Trade-idea tracker with a paper scorecard. Ideas are research to judge, never orders: nothing here trades.
IDEAS = "trade_ideas.json"
STATUSES = ("watching", "open", "stopped", "target", "closed", "expired")
CLOSED = ("stopped", "target", "closed", "expired")


def _load() -> dict:
    d = market.read(IDEAS, {})
    d.setdefault("ideas", [])
    return d


def all_ideas() -> list[dict]:
    return [with_return(i) for i in _load()["ideas"]]


def _f(v):
    return None if v in (None, "") else float(v)


def validate(i: dict) -> dict:
    from ..markets import clean_symbol

    out = {
        "symbol": clean_symbol(i.get("symbol")),
        "direction": str(i.get("direction") or "long").lower(),
        "thesis": str(i.get("thesis") or "").strip()[:1200],
        "entry": _f(i.get("entry")),
        "entry_rule": i.get("entry_rule") or None,
        "stop": _f(i.get("stop")),
        "target": _f(i.get("target")),
        "review": str(i.get("review") or "")[:10] or None,
        "source": str(i.get("source") or "you")[:20],
        "links": [str(u)[:400] for u in (i.get("links") or []) if str(u).startswith("http")][:6],
    }
    if out["direction"] not in ("long", "short"):
        raise ValueError("direction must be long or short")
    if not out["thesis"]:
        raise ValueError("an idea needs a thesis")
    if out["entry"] is not None and out["entry_rule"] not in ("above", "below"):
        raise ValueError("entry_rule must be above or below when there's an entry level")
    if out["review"]:
        date.fromisoformat(out["review"])
    for k in ("entry", "stop", "target"):
        if out[k] is not None and out[k] <= 0:
            raise ValueError(f"{k} must be positive")
    long_ = out["direction"] == "long"
    if out["stop"] and out["target"] and (out["stop"] >= out["target"]) == long_:
        raise ValueError("for a long the stop goes below the target (above it for a short)")
    return out


def add(idea: dict, price: float | None = None, now: datetime | None = None) -> dict:
    """Store a new idea. `price` = current price (fetched if not given) to start it on paper."""
    now = now or datetime.now()
    i = validate(idea)
    if price is None:
        q = market.get([i["symbol"]]).get(i["symbol"])
        price = q["price"] if q else None
    with market.lock():
        d = _load()
        i.update(
            id=max((x["id"] for x in d["ideas"]), default=0) + 1,
            created=now.isoformat(timespec="seconds"),
            start_price=price,
            last_price=price,
            last_at=now.isoformat(timespec="seconds"),
            events=[],
        )
        if i["entry"] is None and price:
            i.update(status="open", open_price=price, opened_at=i["created"])
        else:
            i["status"] = "watching"
        d["ideas"].append(i)
        market.write(IDEAS, d)
    return with_return(i)


def update(idea_id: int, changes: dict, now: datetime | None = None) -> dict:
    """Edit fields, or close it now (changes = {"status": "closed"}) at the last price."""
    now = now or datetime.now()
    with market.lock():
        d = _load()
        i = next((x for x in d["ideas"] if x["id"] == int(idea_id)), None)
        if not i:
            raise KeyError("no such idea")
        if changes.get("status") == "closed" and i["status"] in ("open", "watching"):
            _close(i, "closed", i.get("last_price"), now, "closed by you")
        editable = {k: changes[k] for k in ("thesis", "stop", "target", "review", "links") if k in changes}
        if editable:
            merged = validate({**i, **editable})
            i.update({k: merged[k] for k in editable})
        market.write(IDEAS, d)
        return with_return(i)


def delete(idea_id: int) -> bool:
    with market.lock():
        d = _load()
        n = len(d["ideas"])
        d["ideas"] = [x for x in d["ideas"] if x["id"] != int(idea_id)]
        market.write(IDEAS, d)
        return len(d["ideas"]) < n


def _close(i, status, price, now, why):
    i.update(status=status, closed_at=now.isoformat(timespec="seconds"), close_price=price)
    i.setdefault("events", []).append({"at": now.isoformat(timespec="seconds"), "what": why, "price": price})


def paper_return(i: dict) -> float | None:
    """% gain on paper since it opened (sign flipped for shorts); None until it opens."""
    start = i.get("open_price")
    end = i.get("close_price") if i.get("status") in CLOSED else i.get("last_price")
    if not start or not end:
        return None
    r = (end / start - 1) * 100
    return round(r if i["direction"] == "long" else -r, 2)


def with_return(i: dict) -> dict:
    return {**i, "return_pct": paper_return(i)}


def step(i: dict, price: float, now: datetime) -> list[str]:
    """Apply one new price to one idea. Returns what happened (for alerts)."""
    out = []
    i.update(last_price=price, last_at=now.isoformat(timespec="seconds"))
    long_ = i["direction"] == "long"
    if i["status"] == "watching" and i.get("entry"):
        hit = price >= i["entry"] if i["entry_rule"] == "above" else price <= i["entry"]
        if hit:
            i.update(status="open", open_price=price, opened_at=now.isoformat(timespec="seconds"))
            i.setdefault("events", []).append({"at": i["opened_at"], "what": "entry triggered", "price": price})
            out.append(f"entry triggered at ${price}")
    if i["status"] == "open":
        if i.get("stop") and (price <= i["stop"] if long_ else price >= i["stop"]):
            _close(i, "stopped", price, now, "stop hit: thesis invalidated")
            out.append(f"stop hit at ${price} (paper {paper_return(i):+.1f}%)")
        elif i.get("target") and (price >= i["target"] if long_ else price <= i["target"]):
            _close(i, "target", price, now, "target reached")
            out.append(f"target reached at ${price} (paper {paper_return(i):+.1f}%)")
    if (
        i["status"] in ("open", "watching")
        and i.get("review")
        and now.date().isoformat() >= i["review"]
        and not i.get("review_sent")
    ):
        i["review_sent"] = now.date().isoformat()
        out.append("review date: still valid? close it or set a new date")
    return out


def check(now: datetime | None = None, quotes_fn=None, cfg=None) -> list[tuple[dict, str]]:
    now = now or datetime.now()
    live = [i for i in _load()["ideas"] if i["status"] in ("open", "watching")]
    if not live:
        return []
    q = (quotes_fn or market.get)(sorted({i["symbol"] for i in live}))
    happened = []
    with market.lock():
        d = _load()
        for i in d["ideas"]:
            if i["status"] in ("open", "watching") and i["symbol"] in q:
                for what in step(i, q[i["symbol"]]["price"], now):
                    happened.append((dict(i), what))
        market.write(IDEAS, d)
    from .. import alerts

    for i, what in happened:
        alerts.push(
            {
                "kind": "ideas",
                "key": f"idea|{i['id']}|{what[:20]}|{now.date()}",
                "title": f"Idea {i['symbol']} ({i['direction']}): {what.split(' (')[0]}",
                "message": f"{what}\nThesis: {i['thesis'][:160]}",
            },
            cfg,
            now,
        )
    return happened


def scorecard(ideas: list[dict] | None = None) -> dict:
    ideas = ideas if ideas is not None else all_ideas()
    closed = [i for i in ideas if i["status"] in CLOSED and i.get("return_pct") is not None]
    opened = [i for i in ideas if i["status"] == "open" and i.get("return_pct") is not None]
    avg = lambda xs: round(sum(xs) / len(xs), 2) if xs else None
    by = lambda src: [i["return_pct"] for i in closed if i.get("source") == src]
    return {
        "closed": len(closed),
        "wins": sum(1 for i in closed if i["return_pct"] > 0),
        "win_rate": round(100 * sum(1 for i in closed if i["return_pct"] > 0) / len(closed)) if closed else None,
        "avg_return": avg([i["return_pct"] for i in closed]),
        "open": len(opened),
        "open_avg": avg([i["return_pct"] for i in opened]),
        "watching": sum(1 for i in ideas if i["status"] == "watching"),
        "by_source": {s: {"closed": len(by(s)), "avg_return": avg(by(s))} for s in ("you", "hermes") if by(s)},
    }


# ---- Portfolio risk checks on your synced holdings (data/holdings.json).
RISK = "risk.json"
FUNDS = {"ETFs", "ETF", "Fund", "Funds"}  # heatmap sector names for index funds
LIMITS = {"position": 25, "top3": 70, "sector": 40, "corr": 0.8, "drawdown": 15, "day": -3}


def analyse(positions: list[dict], totals: dict | None, closes: pd.DataFrame | None, sector_of) -> dict:
    """positions = holdings.build() rows (symbol, shares, value, weight); closes = daily closes, one column per symbol."""
    findings = []
    add = lambda level, key, text: findings.append({"level": level, "key": key, "text": text})
    priced = [p for p in positions if p.get("value")]
    w = sorted(((p["symbol"], p.get("weight") or 0) for p in priced), key=lambda x: -x[1])
    single = [x for x in w if (sector_of(x[0]) or "") not in FUNDS]  # a broad fund like SPY isn't a concentration risk
    if single and single[0][1] > LIMITS["position"]:
        add(
            "warn",
            f"pos|{single[0][0]}",
            f"{single[0][0]} is {single[0][1]:.0f}% of your stocks (over {LIMITS['position']}%)",
        )
    top3 = sum(x[1] for x in single[:3])
    if len(single) > 3 and top3 > LIMITS["top3"]:
        add("info", "top3", f"Your top three single stocks are {top3:.0f}% of your stocks")
    sectors: dict[str, float] = {}
    for s, pct in w:
        sec = sector_of(s) or "Unclassified"
        sectors[sec] = sectors.get(sec, 0) + pct
    for sec, pct in sectors.items():
        if pct > LIMITS["sector"] and sec not in FUNDS | {"Unclassified"}:
            add("warn", f"sec|{sec}", f"{sec} is {pct:.0f}% of your stocks (over {LIMITS['sector']}%)")
    corr, dd = None, None
    if closes is not None and not closes.empty:
        rets = closes.pct_change().dropna(how="all")
        cols = [c for c in rets.columns if rets[c].notna().sum() > 40]
        if len(cols) >= 2:
            m = rets[cols].corr()
            pairs = [(a, b, float(m.loc[a, b])) for i, a in enumerate(cols) for b in cols[i + 1 :]]
            hot = sorted([p for p in pairs if p[2] >= LIMITS["corr"]], key=lambda p: -p[2])
            corr = {
                "avg": round(sum(p[2] for p in pairs) / len(pairs), 2),
                "pairs": [{"a": a, "b": b, "corr": round(c, 2)} for a, b, c in hot[:5]],
            }
            for a, b, c in hot[:3]:
                add(
                    "info",
                    f"corr|{a}|{b}",
                    f"{a} and {b} move together (correlation {c:.2f}): less diversified than it looks",
                )
        shares = {p["symbol"]: p["shares"] for p in priced if p["symbol"] in closes.columns}
        if shares:
            value = sum(closes[s].ffill() * n for s, n in shares.items()).dropna()
            if len(value) > 5:
                peak = value.cummax()
                cur = float((value.iloc[-1] / peak.iloc[-1] - 1) * 100)
                worst = float(((value / peak) - 1).min() * 100)
                dd = {"current": round(cur, 1), "max": round(worst, 1), "peak_date": str(value.idxmax().date())}
                if cur <= -LIMITS["drawdown"]:
                    add("warn", "dd", f"Your stocks are {abs(cur):.0f}% below their 6-month peak ({dd['peak_date']})")
    if totals and totals.get("day_pct") is not None and totals["day_pct"] <= LIMITS["day"]:
        add("warn", "day", f"Portfolio down {abs(totals['day_pct']):.1f}% today")
    return {
        "findings": findings,
        "sectors": [{"name": k, "pct": round(v, 1)} for k, v in sorted(sectors.items(), key=lambda x: -x[1])],
        "corr": corr,
        "drawdown": dd,
        "weights": [{"symbol": s, "pct": p} for s, p in w],
    }


def refresh(now: datetime | None = None, cfg=None) -> dict:
    from .. import markets

    now = now or datetime.now()
    h = markets.build_holdings()
    pos = [p for p in h.get("positions", []) if p.get("value")]
    closes = None
    if pos:
        import yfinance as yf

        from ..sources import YF_LOCK

        syms = [p["symbol"] for p in pos]
        with YF_LOCK:
            df = yf.download(
                syms, period="6mo", interval="1d", auto_adjust=True, progress=False, group_by="ticker", threads=True
            )
        closes = pd.DataFrame(
            {s: (df[s]["Close"] if isinstance(df.columns, pd.MultiIndex) else df["Close"]) for s in syms}
        )
    try:
        from agent import heatmap

        sector_of = lambda s: heatmap.info(s).get("sector")
    except Exception:
        sector_of = lambda s: None
    d = {
        "checked": now.isoformat(timespec="seconds"),
        "asof": h.get("asof"),
        "synced_at": h.get("synced_at"),
        **analyse(pos, h.get("totals"), closes, sector_of),
    }
    market.write(RISK, d)
    from .. import alerts

    for f in d["findings"]:
        if f["level"] == "warn":
            alerts.push(
                {
                    "kind": "risk",
                    "key": f"risk|{f['key']}|{now.date()}",
                    "title": "Portfolio check",
                    "message": f"{f['text']} (as of {d['asof'] or now.date()})",
                },
                cfg,
                now,
            )
    return d
