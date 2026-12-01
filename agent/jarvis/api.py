"""FastAPI routes for Jarvis. Streams events with SSE (one POST per message)."""
import json
import queue
import threading

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..config import load
from .llm import StrataLLM
from .loop import LOG, Agent, Session

router = APIRouter(prefix="/api/jarvis")
SESSIONS: dict[str, Session] = {}


def _session(sid):
    if sid not in SESSIONS:
        SESSIONS[sid] = Session(sid)
    return SESSIONS[sid]


PROFILES = ("chat", "assistant", "operator")


def build_agent(llm, cfg, profile):
    """chat: no tools · assistant: built-in tools · operator: built-ins + Windows desktop control."""
    from . import desktop
    from .tools import REGISTRY
    if profile == "chat":
        return Agent(llm, cfg, tools={})
    if profile == "operator":
        return Agent(llm, cfg, tools={**REGISTRY, **desktop.tools(cfg)}, extra_system=desktop.DESKTOP_HINT)
    return Agent(llm, cfg)


class ChatIn(BaseModel):
    session: str
    message: str
    profile: str | None = None


@router.post("/chat")
def chat(c: ChatIn):
    s = _session(c.session)
    if s.running:
        raise HTTPException(409, "Jarvis is still working on the last request. Stop it first.")
    if c.profile in PROFILES:
        s.profile = c.profile
    cfg = load()
    q: queue.Queue = queue.Queue()

    def work():
        try:
            llm = StrataLLM(cfg.get("strata", {}).get("url", ""), cfg.get("strata", {}).get("model"))
            build_agent(llm, cfg, s.profile).run(s, c.message, q.put)
        except Exception as e:
            q.put({"type": "error", "message": str(e)[:400]})
        finally:
            q.put(None)

    threading.Thread(target=work, daemon=True).start()

    def stream():
        while True:
            try:
                ev = q.get(timeout=15)
            except queue.Empty:
                yield ": ping\n\n"  # keeps phone/tunnel connections open while waiting for approval
                continue
            if ev is None:
                break
            yield f"data: {json.dumps(ev, default=str)}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class ApproveIn(BaseModel):
    session: str
    call_id: str
    decision: str  # approve | deny | approve_all


@router.post("/approve")
def approve(a: ApproveIn):
    if a.decision not in ("approve", "deny", "approve_all"):
        raise HTTPException(400, "bad decision")
    s = SESSIONS.get(a.session)
    if not s or a.call_id not in s.pending:
        raise HTTPException(404, "nothing waiting for that")
    s.resolve(a.call_id, a.decision)
    return {"ok": True}


class StopIn(BaseModel):
    session: str | None = None


@router.post("/stop")
def stop(body: StopIn | None = None):
    targets = [SESSIONS[body.session]] if body and body.session in SESSIONS else list(SESSIONS.values())
    for s in targets:
        s.stop()
    return {"stopped": len(targets)}


@router.post("/reset")
def reset(body: StopIn):
    s = SESSIONS.pop(body.session or "", None)
    if s:
        s.stop()
    return {"ok": True}


@router.get("/status")
def status():
    cfg = load()
    url = cfg.get("strata", {}).get("url", "")
    info = {"strata_url": url, "model_ok": False, "models": []}
    if url:
        try:
            info["models"] = StrataLLM(url).models()
            info["model_ok"] = True
        except Exception as e:
            info["error"] = str(e)[:200]
    info["running"] = [s.id for s in SESSIONS.values() if s.running]
    info["profiles"] = PROFILES
    return info


@router.get("/log")
def audit_log(limit: int = 100):
    if not LOG.exists():
        return []
    lines = LOG.read_text(encoding="utf-8").splitlines()[-limit:]
    return [json.loads(l) for l in reversed(lines) if l.strip()]


@router.get("/memory")
def memory_list():
    from . import memory
    return memory.list_all()


@router.delete("/memory/{kind}/{item_id}")
def memory_delete(kind: str, item_id: int):
    from . import memory
    if kind not in ("fact", "note"):
        raise HTTPException(400, "kind must be fact or note")
    return {"result": memory.forget(kind, item_id)}
