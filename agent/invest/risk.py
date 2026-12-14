"""Portfolio risk checks on your synced holdings (data/holdings.json).

  concentration  one position over 25%, top three over 70%
  sectors        one sector over 40% (sectors from the heatmap's Yahoo lookups)
  correlation    pairs of holdings whose daily returns move together (>= 0.8 over 6 months)
  drawdown       how far the portfolio is below its 6-month peak, using today's share counts
  today          the portfolio down 3%+ today
Saved to data/risk.json every 30 minutes. Warnings send one "risk" alert per day each.
"""
from datetime import datetime

import pandas as pd

from . import store

FILE = "risk.json"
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
        add("warn", f"pos|{single[0][0]}", f"{single[0][0]} is {single[0][1]:.0f}% of your stocks (over {LIMITS['position']}%)")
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
            pairs = [(a, b, float(m.loc[a, b])) for i, a in enumerate(cols) for b in cols[i + 1:]]
            hot = sorted([p for p in pairs if p[2] >= LIMITS["corr"]], key=lambda p: -p[2])
            corr = {"avg": round(sum(p[2] for p in pairs) / len(pairs), 2),
                    "pairs": [{"a": a, "b": b, "corr": round(c, 2)} for a, b, c in hot[:5]]}
            for a, b, c in hot[:3]:
                add("info", f"corr|{a}|{b}", f"{a} and {b} move together (correlation {c:.2f}): less diversified than it looks")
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
    return {"findings": findings, "sectors": [{"name": k, "pct": round(v, 1)} for k, v in sorted(sectors.items(), key=lambda x: -x[1])],
            "corr": corr, "drawdown": dd, "weights": [{"symbol": s, "pct": p} for s, p in w]}


def refresh(now: datetime | None = None, cfg=None) -> dict:
    from .. import holdings
    now = now or datetime.now()
    h = holdings.build()
    pos = [p for p in h.get("positions", []) if p.get("value")]
    closes = None
    if pos:
        import yfinance as yf

        from ..sources.market import YF_LOCK
        syms = [p["symbol"] for p in pos]
        with YF_LOCK:
            df = yf.download(syms, period="6mo", interval="1d", auto_adjust=True, progress=False, group_by="ticker", threads=True)
        closes = pd.DataFrame({s: (df[s]["Close"] if isinstance(df.columns, pd.MultiIndex) else df["Close"]) for s in syms})
    try:
        from heatmap import sectors as sec
        sector_of = lambda s: sec.info(s).get("sector")
    except Exception:
        sector_of = lambda s: None
    d = {"checked": now.isoformat(timespec="seconds"), "asof": h.get("asof"), "synced_at": h.get("synced_at"),
         **analyse(pos, h.get("totals"), closes, sector_of)}
    store.write(FILE, d)
    from ..alerts import routines
    for f in d["findings"]:
        if f["level"] == "warn":
            routines.push({"kind": "risk", "key": f"risk|{f['key']}|{now.date()}", "title": "Portfolio check",
                           "message": f"{f['text']} (as of {d['asof'] or now.date()})"}, cfg, now)
    return d
