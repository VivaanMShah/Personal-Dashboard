"""Alerts card: recent alerts, mutes, reminder times and quiet hours, a test alert, and running a routine now."""
import re
from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import background, refresh
from ..alerts import routines
from ..config import load, set_value

router = APIRouter()


@router.get("/api/alerts")
def alerts():
    s, cfg = routines.load_state(), load()
    a = cfg.get("alerts", {})
    return {"muted": {k: s["muted"].get(k, False) for k in routines.KINDS},
            "history": list(reversed(s["history"][-30:])),
            "routines": [{**r, "last": s["ran"].get(r["name"])} for r in cfg.get("routines", routines.DEFAULT_ROUTINES)],
            "phone": bool(a.get("ntfy_topic")), "error": background.STATUS.get("alert_error"),
            "reminders": {"stages": routines.reminder_stages(cfg),
                          "exam": a.get("exam_reminder_hours", 48),
                          "quiet": a.get("quiet_hours", "")},
            "upcoming": routines.upcoming_reminders(refresh.live_snapshot(), datetime.now(), cfg, s)}


class RemindersIn(BaseModel):
    stages: list[float] | None = None
    quiet: str | None = None


@router.post("/api/alerts/reminders")
def alerts_reminders(r: RemindersIn):
    """Change when deadline reminders fire (hours before) and the overnight quiet window."""
    if r.stages is not None:
        st = sorted({x for x in r.stages if 0 < x <= 24 * 14}, reverse=True)
        set_value("alerts", "due_reminders", [int(x) if x == int(x) else x for x in st])
    if r.quiet is not None:
        q = r.quiet.strip()
        if q and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d", q):
            raise HTTPException(400, "quiet hours look like 23:30-07:30")
        set_value("alerts", "quiet_hours", q)
    return alerts()


class MuteIn(BaseModel):
    kind: str
    muted: bool


@router.post("/api/alerts/mute")
def alerts_mute(m: MuteIn):
    if m.kind not in routines.KINDS:
        raise HTTPException(400, "unknown kind")
    return routines.set_mute(m.kind, m.muted)


@router.post("/api/alerts/test")
def alerts_test():
    rec = routines.send({"kind": "test", "key": "test", "title": "Dashboard test alert",
                         "message": "If you see this, alerts work."}, load(), datetime.now())
    s = routines.load_state()
    s["history"].append(rec)
    routines.save_state(s)
    return rec


@router.post("/api/routines/{name}/run")
def routine_run(name: str):
    """Run one routine now (▶ on the Alerts card). Sends even if routines are muted."""
    cfg = load()
    r = next((x for x in cfg.get("routines", routines.DEFAULT_ROUTINES) if x["name"] == name), None)
    if not r:
        raise HTTPException(404, "no such routine")
    if r.get("kind") == "market":
        background.do_refresh()
    s = routines.load_state()
    muted = s["muted"].pop("routine", None)
    rec = routines.run_routine(r, cfg, refresh.live_snapshot(), datetime.now(), s, routines.make_llm(cfg))
    if muted is not None:
        s["muted"]["routine"] = muted
    routines.save_state(s)
    return rec
