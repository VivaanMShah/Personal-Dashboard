"""Pull every source in parallel, write data/snapshot.json. No LLM calls here."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import brief, loops, markets, sources
from . import tasks as task_store
from .config import DATA, load

# ---- Pull every source in parallel, write data/snapshot.json. No LLM calls here.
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
        lists = markets.get()
        nw = cfg["news"]
        jobs = {
            "calendar": (sources.calendar, cfg),
            "gmail": (sources.gmail, cfg),
            "carmen": (sources.fetch_carmen, cfg),
            "notion": (sources.fetch_notion, cfg),
            "market": (sources.fetch_market, markets.all_symbols(lists)),
            "news_market": (sources.fetch_news, nw["market_feeds"], nw.get("per_feed", 6)),
            "news_world": (sources.fetch_news, nw["world_feeds"], nw.get("per_feed", 6)),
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

        mine = [{**t, "source": "mine"} for t in task_store.list_tasks()]
        hidden = task_store.dismissed_keys()  # items you marked as submitted
        auto = [
            t for t in res["carmen"][0] + res["notion"][0] + res["calendar"][0] if task_store.task_key(t) not in hidden
        ]
        tasks = by_due(mine + auto)

        snap = {
            "updated": datetime.now().isoformat(timespec="seconds"),
            "tasks": tasks,
            "calendar": res["calendar"][0],
            "email": [m for m in res["gmail"][0] if not m.get("hidden")],
            "email_hidden": [m for m in res["gmail"][0] if m.get("hidden")],
            **markets.build_lists(lists, res["market"][0]),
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
    jobs = {
        "carmen": (sources.fetch_carmen, cfg),
        "notion": (sources.fetch_notion, cfg),
        "calendar": (sources.calendar, cfg),
    }
    with ThreadPoolExecutor(len(jobs)) as ex:
        futs = {k: ex.submit(_safe, fn, *args) for k, (fn, *args) in jobs.items()}
        res = {k: f.result() for k, f in futs.items()}
    if not _lock.acquire(blocking=False):
        return None  # a full refresh is writing; it has fresher data anyway
    try:
        snap = read()
        if not snap:
            return None
        hidden = task_store.dismissed_keys()
        mine = [{**t, "source": "mine"} for t in task_store.list_tasks()]
        auto = [
            t for t in res["carmen"][0] + res["notion"][0] + res["calendar"][0] if task_store.task_key(t) not in hidden
        ]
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
    lists = markets.get()
    quotes, err = _safe(sources.fetch_market, markets.all_symbols(lists))
    if not _lock.acquire(timeout=90):
        return None
    try:
        snap = read() or {}
        snap.update(markets.build_lists(lists, quotes))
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
        res, err = _safe(sources.fetch_news, nw[k.replace("news_", "") + "_feeds"], nw.get("per_feed", 6))
        items, feed_errs = res or ([], [])
        if items:
            out[k] = items
        errs[k] = err or ("; ".join(feed_errs)[:300] if feed_errs else None)
    return _patch(out, errs, "news_updated")


def refresh_email():
    """Gmail only, every couple of minutes: new mail and read/unread state. The relevance check is cached per message."""
    items, err = _safe(sources.gmail, load())
    out = (
        {}
        if err
        else {"email": [m for m in items if not m.get("hidden")], "email_hidden": [m for m in items if m.get("hidden")]}
    )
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
    mine = [{**t, "source": "mine"} for t in task_store.list_tasks()]
    hidden = task_store.dismissed_keys()
    others = []
    for t in snap.get("tasks", []):
        if t.get("source") == "mine":
            continue
        k = task_store.task_key(t)
        if k not in hidden:
            others.append({**t, "key": k})
    snap["tasks"] = by_due(mine + others)
    email_filter.apply_rules(snap)
    snap["done_today"] = task_store.done_today() + task_store.dismissed_today()
    return snap


# ---- The Today page's data: snapshot, refresh, email sender rules, breaking news, and page prefs.
router = APIRouter()
UI_FILE = DATA / "ui.json"


@router.get("/api/snapshot")
def snapshot():
    """Everything the page shows, with your own tasks merged in live and the refresh status."""
    snap = live_snapshot()
    snap["status"] = loops.STATUS
    return snap


class RefreshReq(BaseModel):
    brief: bool = False


@router.post("/api/refresh")
def do_refresh(req: RefreshReq | None = None):
    if loops.STATUS["refreshing"]:
        return {"ok": True, "already_running": True}
    loops.refresh_in_background(force_brief=bool(req and req.brief))
    return {"ok": True}


class EmailRuleIn(BaseModel):
    who: str
    kind: str  # always | never | clear


@router.post("/api/email/rule")
def email_rule(body: EmailRuleIn):
    """Always show / never show mail from a sender (data/email_rules.json)."""
    from . import email_filter

    if body.kind not in ("always", "never", "clear"):
        raise HTTPException(400, "kind must be always, never or clear")
    try:
        return email_filter.save_rule(body.who, body.kind)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/api/breaking")
def breaking_get():
    """Breaking news: posts the local model rated, with Google News confirmation."""
    from . import breaking

    return breaking.get()


@router.get("/api/ui")
def ui_get():
    """Page layout/theme prefs, shared by every device that opens the dashboard."""
    try:
        return json.loads(UI_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


@router.post("/api/ui")
def ui_set(body: dict):
    raw = json.dumps(body)
    if len(raw) > 20000:
        raise HTTPException(400, "too big")
    UI_FILE.write_text(raw, encoding="utf-8")
    return {"ok": True}
