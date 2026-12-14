"""Latest prices for a handful of symbols, cached a minute so several checks share one Yahoo call."""
import threading
import time

_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()
TTL = 60


def get(symbols, fetch=None) -> dict[str, dict]:
    """{symbol: {price, change_pct, asof}} for the symbols Yahoo answered."""
    symbols = sorted(set(symbols))
    now = time.time()
    with _lock:
        fresh = {s: _cache[s][1] for s in symbols if s in _cache and now - _cache[s][0] < TTL}
    need = [s for s in symbols if s not in fresh]
    if need:
        if fetch is None:
            from ..sources.market import fetch
        try:
            got = {q["symbol"]: q for q in fetch(need)}
        except Exception:
            got = {}
        with _lock:
            for s, q in got.items():
                _cache[s] = (now, q)
        fresh.update(got)
    return fresh
