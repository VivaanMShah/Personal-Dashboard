"""Pull every source in parallel, write data/snapshot.json. No LLM calls here."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from . import brief, market_lists, store
from .config import DATA, load
from .sources import carmen, google_src, market, news, notion

SNAP = DATA / "snapshot.json"
_lock = threading.Lock()


def by_due(tasks):
    """Tasks with a due date first, soonest first; undated ones last."""
    return sorted(tasks, key=lambda t: (t.get("due") is None, t.get("due") or ""))


def _write(snap):
    SNAP.write_text(json.dumps(snap, indent=1, default=str), encoding="utf-8")


def _safe(fn, *a):
    """Run one source; ([], error text) instead of raising, so one broken source never stops a refresh."""
    try:
        return fn(*a), None
    except Exception as e:
        return [], f"{type(e).__name__}: {e}"[:200]


def run(force_brief=False, with_brief=True):
    """Full refresh: every source in parallel, then the brief (if due). Returns the new snapshot."""
    if not _lock.acquire(blocking=False):
        return {"busy": True}
    try:
        cfg = load()
        lists = market_lists.get()
        nw = cfg["news"]
        jobs = {
            "calendar": (google_src.calendar, cfg),
            "gmail": (google_src.gmail, cfg),
            "carmen": (carmen.fetch, cfg),
            "notion": (notion.fetch, cfg),
            "market": (market.fetch, market_lists.all_symbols(lists)),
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
        hidden = store.dismissed_keys()  # items you marked as submitted
        auto = [t for t in res["carmen"][0] + res["notion"][0] + res["calendar"][0] if store.task_key(t) not in hidden]
        tasks = by_due(mine + auto)

        snap = {
            "updated": datetime.now().isoformat(timespec="seconds"),
            "tasks": tasks,
            "calendar": res["calendar"][0],
            "email": [m for m in res["gmail"][0] if not m.get("hidden")],
            "email_hidden": [m for m in res["gmail"][0] if m.get("hidden")],
            **market_lists.build(lists, res["market"][0]),
            "news_market": res["news_market"][0],
            "news_world": res["news_world"][0],
            "errors": errors,
        }
        if with_brief:
            try:
                snap["brief"] = brief.maybe_brief(snap, cfg, force=force_brief)
            except Exception as e:
                snap["brief"] = {"text": None, "skipped": None}
                snap["errors"]["brief"] = str(e)[:200]
        _write(snap)
        return snap
    finally:
        _lock.release()


def refresh_tasks():
    """Quick pass for deadlines only (Carmen, Notion, Google Calendar), every ~90s. No news/markets, no Claude."""
    cfg = load()
    jobs = {"carmen": (carmen.fetch, cfg), "notion": (notion.fetch, cfg), "calendar": (google_src.calendar, cfg)}
    with ThreadPoolExecutor(len(jobs)) as ex:
        futs = {k: ex.submit(_safe, fn, *args) for k, (fn, *args) in jobs.items()}
        res = {k: f.result() for k, f in futs.items()}
    if not _lock.acquire(blocking=False):
        return None  # a full refresh is writing; it has fresher data anyway
    try:
        snap = read()
        if not snap:
            return None
        hidden = store.dismissed_keys()
        mine = [{**t, "source": "mine"} for t in store.list_tasks()]
        auto = [t for t in res["carmen"][0] + res["notion"][0] + res["calendar"][0] if store.task_key(t) not in hidden]
        errors = snap.setdefault("errors", {})
        for k in jobs:
            errors.pop(k, None)
            if res[k][1]:
                errors[k] = res[k][1]
        # a source that failed this round keeps its last good items instead of vanishing
        for k, src in (("carmen", "carmen"), ("notion", "notion")):
            if res[k][1]:
                auto += [t for t in snap.get("tasks", []) if t.get("source") == src]
        if res["calendar"][1]:
            auto += [t for t in snap.get("tasks", []) if t.get("source") in ("calendar", "google")]
        snap["tasks"] = by_due(mine + auto)
        if not res["calendar"][1]:
            snap["calendar"] = res["calendar"][0]
        snap["tasks_updated"] = datetime.now().isoformat(timespec="seconds")
        _write(snap)
        return snap
    finally:
        _lock.release()


def refresh_market():
    """Re-fetch quotes only (after the lists change) and patch the snapshot. No brief, no other sources."""
    lists = market_lists.get()
    quotes, err = _safe(market.fetch, market_lists.all_symbols(lists))
    if not _lock.acquire(timeout=90):
        return None
    try:
        snap = read() or {}
        snap.update(market_lists.build(lists, quotes))
        snap.setdefault("errors", {}).pop("market", None)
        if err:
            snap["errors"]["market"] = err
        _write(snap)
        return snap
    finally:
        _lock.release()


def _patch(fetched: dict, errs: dict, stamp: str):
    """Write some snapshot keys without touching the rest (or the brief). Skips if a full refresh is writing."""
    if not _lock.acquire(timeout=30):
        return None
    try:
        snap = read()
        if not snap:
            return None
        snap.update(fetched)
        errors = snap.setdefault("errors", {})
        for k, e in errs.items():
            errors.pop(k, None)
            if e:
                errors[k] = e
        snap[stamp] = datetime.now().isoformat(timespec="seconds")
        _write(snap)
        return snap
    finally:
        _lock.release()


def refresh_news():
    """Headlines only (RSS), every minute. A feed that fails keeps its last good headlines."""
    nw = load()["news"]
    out, errs = {}, {}
    for k in ("news_market", "news_world"):
        res, err = _safe(news.fetch, nw[k.replace("news_", "") + "_feeds"], nw.get("per_feed", 6))
        items, feed_errs = res or ([], [])
        if items:
            out[k] = items
        errs[k] = err or ("; ".join(feed_errs)[:300] if feed_errs else None)
    return _patch(out, errs, "news_updated")


def refresh_email():
    """Gmail only, every couple of minutes: new mail and read/unread state. The relevance check is cached per message."""
    items, err = _safe(google_src.gmail, load())
    out = {} if err else {"email": [m for m in items if not m.get("hidden")],
                          "email_hidden": [m for m in items if m.get("hidden")]}
    return _patch(out, {"gmail": err}, "email_updated")


def read():
    """The last snapshot written, or None."""
    try:
        return json.loads(SNAP.read_text(encoding="utf-8"))
    except Exception:
        return None


def live_snapshot():
    """The snapshot as the page sees it: your own tasks merged in live (so adds/checks show without a refresh),
    dismissed items hidden, email sender rules applied, and today's finished items."""
    from . import email_filter
    snap = read() or {"tasks": [], "errors": {}, "updated": None}
    mine = [{**t, "source": "mine"} for t in store.list_tasks()]
    hidden = store.dismissed_keys()
    others = []
    for t in snap.get("tasks", []):
        if t.get("source") == "mine":
            continue
        k = store.task_key(t)
        if k not in hidden:
            others.append({**t, "key": k})
    snap["tasks"] = by_due(mine + others)
    email_filter.apply_rules(snap)
    snap["done_today"] = store.done_today() + store.dismissed_today()
    return snap
