"""Discovery: stocks from the whole US market, not just your holdings and watchlist.

Pulls Yahoo's market-wide screens (undervalued growth, undervalued large caps, growth tech, most active, gainers,
losers, small-cap gainers), merges them, drops the junk (tiny caps, penny stocks, non-equities) and scores what's left
by how many screens it shows up in, valuation and analyst rating. Your own symbols are marked, not removed, so the
trade-idea job can compare outside names with what you already have. Cached 3 hours. Information only; nothing trades.
"""
import time

SCREENS = {"undervalued_growth_stocks": "undervalued growth", "undervalued_large_caps": "undervalued large cap",
           "growth_technology_stocks": "growth tech", "most_actives": "most active", "day_gainers": "big gainer today",
           "day_losers": "big loser today", "small_cap_gainers": "small-cap gainer"}
MIN_CAP = 2e9
MIN_PRICE = 5
_cache: dict = {}
TTL = 3 * 3600


def _pull(name: str, count: int = 40) -> list[dict]:
    import yfinance as yf
    return (yf.screen(name, count=count) or {}).get("quotes", [])


def _rating(q) -> float | None:
    r = str(q.get("averageAnalystRating") or "").split(" ")[0]
    try:
        return float(r)  # 1 = strong buy ... 5 = sell
    except ValueError:
        return None


def candidates(limit: int = 25, pull=None, mine: set | None = None) -> list[dict]:
    """Best-looking names across the market right now, with why each one showed up."""
    key = ("c", limit)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < TTL and pull is None:
        return hit[1]
    pull = pull or _pull
    if mine is None:
        from . import tickers
        try:
            mine = set(tickers.universe())
        except Exception:
            mine = set()
    rows: dict[str, dict] = {}
    for scr, label in SCREENS.items():
        try:
            quotes = pull(scr)
        except Exception:
            continue
        for q in quotes:
            s = q.get("symbol") or ""
            if q.get("quoteType") != "EQUITY" or "." in s or "-" in s and not s.endswith(("-A", "-B")):
                continue
            cap, price = q.get("marketCap") or 0, q.get("regularMarketPrice") or 0
            if cap < MIN_CAP or price < MIN_PRICE:
                continue
            r = rows.setdefault(s, {"symbol": s, "name": q.get("shortName") or q.get("longName") or s, "price": round(price, 2),
                                    "change_pct": round(q.get("regularMarketChangePercent") or 0, 2), "market_cap": cap,
                                    "pe": q.get("trailingPE"), "fwd_pe": q.get("forwardPE"), "rating": _rating(q),
                                    "year_pct": q.get("fiftyTwoWeekChangePercent"), "why": [], "yours": s in mine})
            if label not in r["why"]:
                r["why"].append(label)
    out = list(rows.values())
    for r in out:
        sc = 1.0 * len(r["why"])
        sc += 1.0 if any(w.startswith("undervalued") for w in r["why"]) else 0
        sc += (3 - r["rating"]) * 0.6 if r["rating"] else 0
        if r["fwd_pe"] and 0 < r["fwd_pe"] < 25:
            sc += 0.5
        if r["why"] == ["big loser today"] or r["why"] == ["most active"]:
            sc -= 0.8  # a single noisy reason isn't much of a lead
        r["score"] = round(sc, 2)
    out.sort(key=lambda r: -r["score"])
    out = out[:limit]
    if pull is _pull:
        _cache[key] = (time.time(), out)
    return out


def brief(rows: list[dict]) -> str:
    """Lines for a prompt."""
    def f(v, nd=1):
        return "-" if v is None else f"{v:.{nd}f}"
    return "\n".join(f"- {r['symbol']} ({r['name']}): ${r['price']} ({r['change_pct']:+.2f}% today), cap ${r['market_cap'] / 1e9:.0f}B, "
                     f"P/E {f(r['pe'])}, fwd {f(r['fwd_pe'])}, analysts {f(r['rating'])}/5 (1=strong buy), 1y {f(r['year_pct'])}%; "
                     f"why: {', '.join(r['why'])}{' [already yours]' if r['yours'] else ''}" for r in rows)
