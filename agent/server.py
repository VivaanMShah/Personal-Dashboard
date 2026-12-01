"""Dashboard web server + hourly auto refresh."""
import json
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import refresh, store
from .config import ROOT, SECRETS, load, set_value

_status = {"refreshing": False, "last_error": None, "google_auth": None}


def _do_refresh(force_brief=False):
    _status["refreshing"] = True
    try:
        refresh.run(force_brief=force_brief)
        _status["last_error"] = None
    except Exception as e:
        _status["last_error"] = str(e)
    finally:
        _status["refreshing"] = False


def _loop():
    minutes = load()["server"].get("refresh_minutes", 60)
    while True:
        _do_refresh()
        time.sleep(minutes * 60)


def _alert_loop():
    from .jarvis import routines
    while True:
        try:
            cfg = load()
            routines.tick(cfg, snapshot, llm=routines.make_llm(cfg), refresh_fn=_do_refresh)
        except Exception as e:
            _status["alert_error"] = str(e)[:300]
        time.sleep(60)


@asynccontextmanager
async def _lifespan(_app):
    threading.Thread(target=_loop, daemon=True).start()
    threading.Thread(target=_alert_loop, daemon=True).start()
    yield


app = FastAPI(title="Vivaan Dashboard", lifespan=_lifespan)

from .jarvis.api import router as _jarvis  # noqa: E402
app.include_router(_jarvis)


NEXT_OUT = ROOT / "web-next" / "out"


@app.get("/")
def index():
    """Next.js app if it's been built (web-next/out), else the classic page."""
    if (NEXT_OUT / "index.html").exists():
        return FileResponse(NEXT_OUT / "index.html")
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/classic")
def classic():
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/api/snapshot")
def snapshot():
    snap = refresh.read() or {"tasks": [], "errors": {}, "updated": None}
    # merge your own tasks live so adds/checks show without a full refresh
    mine = [{**t, "source": "mine"} for t in store.list_tasks()]
    others = [t for t in snap.get("tasks", []) if t.get("source") != "mine"]
    snap["tasks"] = sorted(mine + others, key=lambda t: (t.get("due") is None, t.get("due") or ""))
    snap["status"] = _status
    snap["done_today"] = store.done_today()
    return snap


class RefreshReq(BaseModel):
    brief: bool = False


@app.post("/api/refresh")
def do_refresh(req: RefreshReq | None = None):
    if _status["refreshing"]:
        return {"ok": True, "already_running": True}
    threading.Thread(target=_do_refresh, kwargs={"force_brief": bool(req and req.brief)}, daemon=True).start()
    return {"ok": True}


class TaskIn(BaseModel):
    title: str
    due: str | None = None
    priority: int = 2


@app.post("/api/tasks")
def add(t: TaskIn):
    if not t.title.strip():
        raise HTTPException(400, "empty title")
    return {"id": store.add_task(t.title, t.due, t.priority)}


@app.post("/api/tasks/{task_id}/done")
def done(task_id: int):
    store.set_done(task_id, True)
    return {"ok": True}


@app.post("/api/tasks/{task_id}/undo")
def undo(task_id: int):
    store.set_done(task_id, False)
    return {"ok": True}


@app.delete("/api/tasks/{task_id}")
def delete(task_id: int):
    store.delete_task(task_id)
    return {"ok": True}


class ChatIn(BaseModel):
    messages: list[dict]


@app.post("/api/strata/chat")
def strata_chat(c: ChatIn):
    """Proxies to the local model so the laptop only needs one SSH tunnel.
    Assumes an OpenAI-style /v1/chat/completions endpoint; adjust when you wire Strata in."""
    import requests

    url = load().get("strata", {}).get("url", "").rstrip("/")
    if not url:
        raise HTTPException(400, "Set [strata] url in config.toml")
    try:
        r = requests.post(f"{url}/v1/chat/completions", json={"messages": c.messages, "stream": False}, timeout=300,
                          headers={"Authorization": f"Bearer {k}"} if (k := load().get("strata", {}).get("api_key")) else {})
        r.raise_for_status()
        return {"reply": r.json()["choices"][0]["message"]["content"]}
    except Exception as e:
        raise HTTPException(502, f"Strata error: {e}")


class AskIn(BaseModel):
    question: str
    history: list[dict] = []


@app.post("/api/ask")
def ask(a: AskIn):
    """Ask Claude; it can also add, complete or reschedule your own tasks."""
    from . import assistant
    if not a.question.strip():
        raise HTTPException(400, "empty question")
    try:
        return assistant.ask(a.question, snapshot(), a.history, load())
    except Exception as e:
        raise HTTPException(502, str(e)[:300])


@app.get("/api/alerts")
def alerts():
    from .jarvis import routines
    s, cfg = routines.load_state(), load()
    return {"muted": {k: s["muted"].get(k, False) for k in routines.KINDS},
            "history": list(reversed(s["history"][-30:])),
            "routines": [{**r, "last": s["ran"].get(r["name"])} for r in cfg.get("routines", routines.DEFAULT_ROUTINES)],
            "phone": bool(cfg.get("alerts", {}).get("ntfy_topic")), "error": _status.get("alert_error")}


class MuteIn(BaseModel):
    kind: str
    muted: bool


@app.post("/api/alerts/mute")
def alerts_mute(m: MuteIn):
    from .jarvis import routines
    if m.kind not in routines.KINDS:
        raise HTTPException(400, "unknown kind")
    return routines.set_mute(m.kind, m.muted)


@app.post("/api/alerts/test")
def alerts_test():
    from datetime import datetime
    from .jarvis import routines
    now = datetime.now()
    rec = routines.send({"kind": "test", "key": "test", "title": "Dashboard test alert",
                         "message": "If you see this, alerts work."}, load(), now)
    s = routines.load_state()
    s["history"].append(rec)
    routines.save_state(s)
    return rec


@app.post("/api/routines/{name}/run")
def routine_run(name: str):
    from datetime import datetime
    from .jarvis import routines
    cfg = load()
    r = next((x for x in cfg.get("routines", routines.DEFAULT_ROUTINES) if x["name"] == name), None)
    if not r:
        raise HTTPException(404, "no such routine")
    if r.get("kind") == "market":
        _do_refresh()
    s = routines.load_state()
    muted = s["muted"].pop("routine", None)  # a manual run always sends
    rec = routines.run_routine(r, cfg, snapshot(), datetime.now(), s, routines.make_llm(cfg))
    if muted is not None:
        s["muted"]["routine"] = muted
    routines.save_state(s)
    return rec


@app.get("/api/suggestions")
def suggestions(force: bool = False):
    from . import assistant
    try:
        return assistant.suggestions(snapshot(), load(), force=force)
    except Exception as e:
        raise HTTPException(502, str(e)[:300])


@app.post("/api/action")
def action(a: dict):
    """Accept one suggestion (same allowed actions as the chat)."""
    from . import assistant
    try:
        return {"done": assistant.apply(a)}
    except Exception as e:
        raise HTTPException(400, str(e))


# ---------- connect sources from the page ----------
SETTABLE = {
    ("carmen", "ics_url"), ("carmen", "api_token"),
    ("notion", "token"), ("notion", "database_id"),
}


class SettingIn(BaseModel):
    section: str
    key: str
    value: str


@app.post("/api/settings")
def settings(s: SettingIn):
    if (s.section, s.key) not in SETTABLE:
        raise HTTPException(400, "not editable here")
    set_value(s.section, s.key, s.value.strip())
    threading.Thread(target=_do_refresh, daemon=True).start()
    return {"ok": True}


@app.get("/api/setup")
def setup():
    cfg = load()
    from .sources.google_src import TOKEN
    from .config import resolve
    return {
        "google": TOKEN.exists(),
        "google_creds": resolve(cfg["google"]["credentials_file"]).exists(),
        "carmen": bool(cfg["carmen"].get("ics_url") or cfg["carmen"].get("api_token")),
        "notion": bool(cfg["notion"].get("token") and cfg["notion"].get("database_id")),
        "google_auth": _status["google_auth"],
    }


@app.post("/api/connect/google/credentials")
def google_credentials(body: dict):
    if "installed" not in body and "web" not in body:
        raise HTTPException(400, "That isn't a Google OAuth client file")
    path = SECRETS / "google_credentials.json"
    path.write_text(json.dumps(body))
    set_value("google", "credentials_file", "secrets/google_credentials.json")
    return {"ok": True}


@app.post("/api/connect/google")
def google_connect():
    """Opens Google's sign-in in your browser; finishes in the background."""
    from .sources import google_src

    def run():
        _status["google_auth"] = "waiting"
        try:
            google_src.get_creds(load(), interactive=True)
            _status["google_auth"] = "ok"
            _do_refresh()
        except Exception as e:
            _status["google_auth"] = f"error: {e}"[:200]
    threading.Thread(target=run, daemon=True).start()
    return {"ok": True}


# Next.js static assets (/_next/..., manifest, icon). Mounted last so /api routes win.
if NEXT_OUT.exists():
    from fastapi.staticfiles import StaticFiles
    app.mount("/", StaticFiles(directory=NEXT_OUT, html=True), name="next")
