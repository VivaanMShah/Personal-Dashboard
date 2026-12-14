"""HTTP routes for the chat agent. Mounted at /api/chat (and at the old /api/jarvis path, so cached pages keep working).

POST /chat      one message; streams the agent's events back as SSE (text, think, tool cards, done)
POST /approve   Approve / Deny / Approve-all for a waiting tool call
POST /stop      stop one session (or all), killing any running tool
POST /reset     forget a session
GET  /status    which model is up and which sessions are running
GET  /log       the tool audit log (Log tab)
GET  /memory    saved facts and notes; DELETE /memory/{kind}/{id}
"""
import json
import queue
import threading

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..config import load
from ..llm.client import LLMError, LocalLLM
from .loop import LOG, Agent, Session

router = APIRouter()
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
    # the conversation so far as the page has it (after you edit, delete or regenerate); replaces the server's copy
    history: list | None = None


@router.post("/chat")
def chat(c: ChatIn):
    s = _session(c.session)
    if s.running:
        raise HTTPException(409, "The chat is still working on the last request. Stop it first.")
    if c.profile in PROFILES:
        s.profile = c.profile
    if c.history is not None:
        s.history = [{"role": m["role"], "content": str(m.get("content") or "")} for m in c.history
                     if isinstance(m, dict) and m.get("role") in ("user", "assistant") and m.get("content")]
    cfg = load()
    q: queue.Queue = queue.Queue()

    def work():
        try:
            from ..llm import local
            llm = local.client(cfg)
            if not llm:
                raise LLMError("No local model is running. Press Start in the Chat tab.")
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
    from ..llm import local
    found = local.find(cfg, fresh=True)
    url = found["url"] if found else (cfg.get("basalt", {}).get("url") or cfg.get("strata", {}).get("url", ""))
    # state: ready | no_model (server up, nothing loaded) | offline | unset
    info = {"url": url, "engine": found["kind"] if found else None, "model_ok": False, "models": [],
            "state": "unset" if not url else "offline"}
    if url:
        try:
            loaded = LocalLLM(url, api_key=found["api_key"] if found else None).model_info()
            info["models"] = [m["id"] for m in loaded]
            info["model"] = loaded[0] if loaded else None
            info["model_ok"] = bool(loaded)
            info["state"] = "ready" if loaded else "no_model"
        except Exception as e:
            info["error"] = str(e)[:200]
    info["running"] = [s.id for s in SESSIONS.values() if s.running]
    info["profiles"] = PROFILES
    return info


@router.get("/session/{sid}")
def session_info(sid: str):
    """Does the server still hold this chat? (The page keeps its own copy; a server restart forgets.)"""
    s = SESSIONS.get(sid)
    return {"known": bool(s and s.history), "turns": sum(1 for m in (s.history if s else []) if m["role"] == "user")}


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
