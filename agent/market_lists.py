"""Named ticker lists ("Indices & macro", "Watchlist", anything you add).

Used by the Markets card and the Heatmap tab. Stored in data/market_lists.json, served at /api/market/lists.
The first list is the market overview; the rest count as watchlists (±move alerts).
"""
import json
import re
import threading

from .config import DATA, load

FILE = DATA / "market_lists.json"
SYMBOL = re.compile(r"^[A-Z0-9^.=\-]{1,15}$")
MAX_LISTS, MAX_SYMBOLS, MAX_NAME = 12, 50, 40
_lock = threading.Lock()


def _seed():
    """First run: start from the indices/watchlist in config.toml [market]."""
    m = load().get("market", {})
    return [
        {"name": "Indices & macro", "symbols": list(m.get("indices", []))},
        {"name": "Watchlist", "symbols": list(m.get("watchlist", []))},
    ]


def clean_symbol(s) -> str:
    s = str(s or "").strip().upper()
    if not SYMBOL.match(s):
        raise ValueError(f"'{s}' isn't a valid ticker")
    return s


def validate(lists) -> list:
    if not isinstance(lists, list) or not lists:
        raise ValueError("need at least one list")
    if len(lists) > MAX_LISTS:
        raise ValueError(f"at most {MAX_LISTS} lists")
    out, names = [], set()
    for lst in lists:
        name = str((lst or {}).get("name", "")).strip()[:MAX_NAME]
        if not name:
            raise ValueError("every list needs a name")
        if name.lower() in names:
            raise ValueError(f"two lists are called '{name}'")
        names.add(name.lower())
        syms = []
        for s in lst.get("symbols") or []:
            s = clean_symbol(s)
            if s not in syms:
                syms.append(s)
        if len(syms) > MAX_SYMBOLS:
            raise ValueError(f"'{name}' has more than {MAX_SYMBOLS} tickers")
        out.append({"name": name, "symbols": syms})
    return out


def get() -> list:
    with _lock:
        try:
            return validate(json.loads(FILE.read_text(encoding="utf-8"))["lists"])
        except FileNotFoundError:
            lists = _seed()
            FILE.write_text(json.dumps({"lists": lists}, indent=1), encoding="utf-8")
            return lists
        except Exception:
            return _seed()


def save(lists) -> list:
    lists = validate(lists)
    with _lock:
        FILE.write_text(json.dumps({"lists": lists}, indent=1), encoding="utf-8")
    return lists


def all_symbols(lists) -> list:
    seen = []
    for lst in lists:
        for s in lst["symbols"]:
            if s not in seen:
                seen.append(s)
    return seen


def build(lists, quotes) -> dict:
    """Snapshot keys: market_lists (for the page), plus market/watchlist for brief, alerts and Jarvis."""
    by = {q["symbol"]: q for q in quotes}
    out = [{"name": l["name"], "quotes": [by[s] for s in l["symbols"] if s in by],
            "missing": [s for s in l["symbols"] if s not in by]} for l in lists]
    watch, seen = [], set(lists[0]["symbols"]) if lists else set()
    for l in lists[1:]:
        for s in l["symbols"]:
            if s in by and s not in seen:
                seen.add(s)
                watch.append(by[s])
    return {"market_lists": out, "market": out[0]["quotes"] if out else [], "watchlist": watch}
