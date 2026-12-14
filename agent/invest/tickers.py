"""Which stocks you care about (holdings + watchlists) and spotting them in a headline.

tag("Nvidia beats estimates as SoFi slides", universe()) -> ["NVDA", "SOFI"]
A headline matches a ticker by its symbol in capitals (NVDA, $NVDA) or by one of its names: built-in aliases,
the company name Yahoo gives (minus Inc/Corp...), and `[invest] aliases = {INTR = ["Inter&Co"]}` in config.toml.
"""
import json
import re

from ..config import DATA, load

ALIASES = {
    "NVDA": ["nvidia"], "AAPL": ["apple"], "MSFT": ["microsoft"], "GOOGL": ["google", "alphabet"], "GOOG": ["google", "alphabet"],
    "AMD": ["advanced micro devices"], "INTC": ["intel"], "TSLA": ["tesla"], "AMZN": ["amazon"], "META": ["meta platforms"],
    "SOFI": ["sofi"], "RKLB": ["rocket lab"], "INTR": ["inter&co", "inter & co"], "SPY": ["s&p 500", "spdr s&p"],
    "QQQ": ["nasdaq 100", "nasdaq-100"], "FITB": ["fifth third"], "PSIX": ["power solutions international"],
}
SUFFIX = re.compile(r"[,.]?\s+(inc|incorporated|corp|corporation|co|company|holdings?|group|ltd|limited|plc|n\.?v|s\.?a|"
                    r"class [a-c]|technologies|technology|usa|trust|etf|common stock)\.?\b.*$", re.I)


def holdings() -> list[str]:
    try:
        d = json.loads((DATA / "holdings.json").read_text(encoding="utf-8"))
        return [p["symbol"] for p in d.get("positions", []) if p.get("symbol")]
    except Exception:
        return []


def watchlist() -> list[str]:
    """Every symbol in your lists except the first (indices & macro)."""
    try:
        from .. import market_lists
        lists = market_lists.get()
        return [s for l in lists[1:] for s in l["symbols"]]
    except Exception:
        return []


def stocks(symbols) -> list[str]:
    """Plain tickers only (no ^GSPC, futures, FX or crypto pairs), in order, no repeats."""
    seen, out = set(), []
    for s in symbols:
        if re.fullmatch(r"[A-Z][A-Z.]{0,5}", s or "") and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def universe() -> list[str]:
    """Holdings first, then watchlist stocks."""
    return stocks(holdings() + watchlist())


def names(symbol: str) -> list[str]:
    out = list(ALIASES.get(symbol, []))
    extra = (load().get("invest", {}).get("aliases") or {}).get(symbol)
    out += [extra] if isinstance(extra, str) else list(extra or [])
    try:
        from heatmap import sectors
        full = (sectors.info(symbol).get("name") or "").strip()
    except Exception:
        full = ""
    short = SUFFIX.sub("", full).strip(" ,.&-").lower()
    # a short one-word name ("inter", "amd") would match ordinary words; the symbol covers those
    if short and short != symbol.lower() and (len(short) >= 6 or " " in short):
        out.append(short)
    return [n.lower() for n in dict.fromkeys(out) if n]


def tag(text: str, universe_: list[str], name_fn=names) -> list[str]:
    """Tickers from `universe_` that `text` is about."""
    hits = []
    low = (text or "").lower()
    for s in universe_:
        if re.search(rf"(?<![A-Za-z0-9])\$?{re.escape(s)}(?![A-Za-z0-9])", text or ""):
            hits.append(s)
            continue
        if any(re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", low) for n in name_fn(s)):
            hits.append(s)
    return hits
