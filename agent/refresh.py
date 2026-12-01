"""Pull every source in parallel, write data/snapshot.json. No LLM calls here."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from . import brief, store
from .config import DATA, load
from .sources import carmen, google_src, market, news, notion

SNAP = DATA / "snapshot.json"
_lock = threading.Lock()


def _safe(fn, *a):
    try:
        return fn(*a), None
    except Exception as e:
        return [], f"{type(e).__name__}: {e}"[:200]


def run(force_brief=False, with_brief=True):
    if not _lock.acquire(blocking=False):
        return {"busy": True}
    try:
        cfg = load()
        m = cfg["market"]
        nw = cfg["news"]
        jobs = {
            "calendar": (google_src.calendar, cfg),
            "gmail": (google_src.gmail, cfg),
            "carmen": (carmen.fetch, cfg),
            "notion": (notion.fetch, cfg),
            "indices": (market.fetch, m["indices"]),
            "watchlist": (market.fetch, m.get("watchlist", [])),
            "news_market": (news.fetch, nw["market_feeds"], nw.get("per_feed", 6)),
            "news_world": (news.fetch, nw["world_feeds"], nw.get("per_feed", 6)),
        }
        with ThreadPoolExecutor(len(jobs)) as ex:
            futs = {k: ex.submit(_safe, fn, *args) for k, (fn, *args) in jobs.items()}
            res = {k: f.result() for k, f in futs.items()}

        errors = {k: e for k, (_, e) in res.items() if e}
        for k in ("news_market", "news_world"):
            items, feed_errs = res[k][0] if res[k][0] else ([], [])
            res[k] = (items, None)
            if feed_errs:
                errors[k] = "; ".join(feed_errs)[:300]

        mine = [{**t, "source": "mine"} for t in store.list_tasks()]
        auto = res["carmen"][0] + res["notion"][0] + res["calendar"][0]
        tasks = sorted(mine + auto, key=lambda t: (t.get("due") is None, t.get("due") or ""))

        snap = {
            "updated": datetime.now().isoformat(timespec="seconds"),
            "tasks": tasks,
            "calendar": res["calendar"][0],
            "email": res["gmail"][0],
            "market": res["indices"][0],
            "watchlist": res["watchlist"][0],
            "news_market": res["news_market"][0],
            "news_world": res["news_world"][0],
            "errors": errors,
            "strata_url": cfg.get("strata", {}).get("url", ""),
        }
        if with_brief:
            try:
                snap["brief"] = brief.maybe_brief(snap, cfg, force=force_brief)
            except Exception as e:
                snap["brief"] = {"text": None, "skipped": None}
                snap["errors"]["brief"] = str(e)[:200]
        SNAP.write_text(json.dumps(snap, indent=1, default=str), encoding="utf-8")
        return snap
    finally:
        _lock.release()


def read():
    try:
        return json.loads(SNAP.read_text(encoding="utf-8"))
    except Exception:
        return None
