"""Journal (/api/journal), self-edit proposals (/api/selfedit, /preview/<id>/) and focus sessions (/api/focus)."""

import mimetypes
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel

from . import history, journal, selfedit

router = APIRouter()


# ---------------- investing journal ----------------
class EntryIn(BaseModel):
    symbol: str
    thesis: str
    sell_if: str = ""
    horizon: str = ""
    conviction: int = 3
    status: str = "active"


@router.get("/api/journal")
def journal_list():
    return {"entries": journal.entries(), "missing": journal.missing(10), "report": journal.report()}


@router.post("/api/journal")
def journal_save(e: EntryIn):
    if e.status not in ("active", "closed"):
        raise HTTPException(400, "status is active or closed")
    try:
        return journal.save_entry(e.model_dump())
    except ValueError as x:
        raise HTTPException(400, str(x))


@router.delete("/api/journal/{symbol}")
def journal_delete(symbol: str):
    return {"ok": journal.delete(symbol.upper())}


@router.post("/api/journal/check")
def journal_check():
    return {"new": journal.check()}


# ---------------- self-edit ----------------
class ProposeIn(BaseModel):
    request: str


@router.get("/api/selfedit")
def selfedit_list():
    return {"proposals": [{k: v for k, v in p.items() if k != "base"} for p in selfedit.proposals()]}


@router.post("/api/selfedit")
def selfedit_propose(body: ProposeIn):
    try:
        p = selfedit.propose(body.request, source="page")
    except (ValueError, RuntimeError) as x:
        raise HTTPException(400, str(x))
    return {k: v for k, v in p.items() if k != "base"}


@router.get("/api/selfedit/{pid}/diff")
def selfedit_diff(pid: str):
    try:
        selfedit.get(pid)
    except Exception:
        raise HTTPException(404, "no such proposal")
    return {"diff": selfedit.diff_text(pid)}


@router.get("/preview/{pid}/{path:path}", include_in_schema=False)
def preview(pid: str, path: str = ""):
    """The page as built in a proposal's copy. Its /api calls go to the real server (they're relative)."""
    try:
        selfedit.get(pid)
    except Exception:
        raise HTTPException(404, "no such proposal")
    if path.startswith("api/"):
        return RedirectResponse("../../../" + path, status_code=307)
    out = (selfedit.DIR / pid / "repo" / "web-next" / "out").resolve()
    f = (out / (path or "index.html")).resolve()
    if out not in f.parents and f != out:
        raise HTTPException(404)
    if f.is_dir():
        f = f / "index.html"
    if not f.exists() and f.with_suffix(".html").exists():
        f = f.with_suffix(".html")
    if not f.exists():
        raise HTTPException(404, "preview not built (or the proposal was applied/rejected)")
    return FileResponse(f, media_type=mimetypes.guess_type(f.name)[0] or "application/octet-stream")


# ---------------- focus sessions ----------------
class FocusIn(BaseModel):
    title: str
    minutes: float
    started: str = ""
    done: bool = True


@router.post("/api/focus")
def focus_log(f: FocusIn):
    if not 0 < f.minutes <= 600:
        raise HTTPException(400, "minutes out of range")
    start = f.started or (datetime.now() - timedelta(minutes=f.minutes)).isoformat(timespec="seconds")
    history.add(
        "focus",
        start,
        f.title[:200] or "Focus",
        f"{round(f.minutes)} min{'' if f.done else ' (stopped early)'}",
        ts=start,
        meta={"minutes": round(f.minutes, 1), "done": f.done},
    )
    return {"ok": True, **focus_today()}


class FocusStart(BaseModel):
    title: str
    minutes: float = 25
    opts: dict = {}


@router.post("/api/focus/start")
def focus_start(f: FocusStart):
    from . import focus

    try:
        return {"state": focus.start(f.title, f.minutes, f.opts), **focus_today()}
    except ValueError as x:
        raise HTTPException(400, str(x))


@router.post("/api/focus/stop")
def focus_stop(completed: bool = True):
    from . import focus

    s = focus.stop(completed=completed)
    return {"stopped": s, **focus_today()}


@router.get("/api/focus")
def focus_today():
    day = datetime.now().strftime("%Y-%m-%d")
    rows = [r for r in history.recent("focus", 60) if r["ts"].startswith(day)]
    week_ago = (datetime.now() - timedelta(days=7)).isoformat()
    week = [r for r in history.recent("focus", 300) if r["ts"] >= week_ago]
    mins = lambda rs: round(sum((r.get("meta") or {}).get("minutes", 0) for r in rs))
    from . import focus
    from .config import load

    return {
        "today": rows,
        "today_min": mins(rows),
        "week_min": mins(week),
        "sessions_today": len(rows),
        "state": focus.state(),
        "close_apps": load().get("focus", {}).get("close_apps") or [],
    }


# ---------------- options thesis + signal lab ----------------
@router.get("/api/options/expiries")
def option_expiries(symbol: str):
    from .invest import signals

    try:
        return {"symbol": symbol.upper(), "expiries": signals.expiries(symbol.upper())}
    except Exception as x:
        raise HTTPException(400, f"{type(x).__name__}: {x}"[:200])


@router.get("/api/options/thesis")
def option_thesis(symbol: str, target: float, by: str = ""):
    from .invest import signals

    try:
        return signals.thesis(symbol, target, by or None)
    except Exception as x:
        raise HTTPException(400, f"{x}"[:200])


class RuleIn(BaseModel):
    name: str
    when: list[dict]
    hold: int = 10
    symbols: list[str] = []
    live: bool = True


@router.get("/api/signals")
def signals_list():
    from .invest import signals

    rs = signals.rules()
    return {
        "rules": [{**r, "live_stats": signals.live_stats(r), "fired": r.get("fired", [])[-20:]} for r in rs],
        "indicators": list(signals.INDICATORS),
        "ops": list(signals.OPS),
        "default_symbols": signals.default_symbols(),
    }


@router.post("/api/signals/backtest")
def signals_backtest(r: RuleIn):
    from .invest import signals

    try:
        return signals.backtest(r.model_dump())
    except ValueError as x:
        raise HTTPException(400, str(x))


@router.post("/api/signals")
def signals_save(r: RuleIn):
    from .invest import signals

    try:
        bt = signals.backtest(r.model_dump())
        return signals.save(r.model_dump(), bt)
    except ValueError as x:
        raise HTTPException(400, str(x))


@router.delete("/api/signals/{name}")
def signals_delete(name: str):
    from .invest import signals

    return {"ok": signals.delete(name)}


# ---------------- research studio ----------------
@router.get("/api/research/context")
def research_context(q: str):
    from . import research

    if not q.strip():
        raise HTTPException(400, "type a ticker or a topic")
    return research.context(q)


class BriefIn(BaseModel):
    q: str


@router.post("/api/research/brief")
def research_brief(b: BriefIn):
    """The local model writes a short note from the gathered context, streamed as SSE: {type: text|done|error, data}."""
    from fastapi.responses import StreamingResponse

    from . import research

    def gen():
        ctx = research.context(b.q)
        yield research.sse("context", {"type": ctx["type"], "symbol": ctx.get("symbol")})
        for kind, data in research.stream_brief(ctx):
            yield research.sse(kind, data)

    return StreamingResponse(
        gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )
