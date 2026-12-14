"""HTTP routes for the Chat tab's Hermes / OpenCode modes. Mounted at /api/agent.

POST /chat      one message; streams events back as SSE (same event shapes as /api/chat/chat)
POST /approve   Approve / Deny / Always-this-chat for a waiting tool call
POST /stop      stop one chat (or all)
POST /reset     forget a chat and close its agent process (delete=true also deletes its Hermes session)
GET  /status    modes, the default code folder, and which chats are running
GET  /hermes    Hermes' own session list, so the chat list matches Hermes
POST /open      load a Hermes session's conversation into a chat
POST /rename    rename a chat's Hermes session
"""
import json
import queue
import threading
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..config import load
from . import modes, sessions

router = APIRouter(prefix="/api/agent")


class ChatIn(BaseModel):
    session: str
    message: str
    mode: str = modes.DEFAULT
    cwd: str | None = None       # Code mode's folder
    agent_session: str | None = None  # the Hermes session this chat is linked to
    history: list | None = None  # the conversation as the page has it


def _clean_history(h):
    if h is None:
        return None
    return [{"role": m["role"], "content": str(m.get("content") or "")} for m in h
            if isinstance(m, dict) and m.get("role") in ("user", "assistant") and m.get("content")]


@router.post("/chat")
def chat(c: ChatIn):
    if c.mode not in modes.MODES:
        raise HTTPException(400, f"unknown mode {c.mode}")
    if not c.message.strip():
        raise HTTPException(400, "empty message")
    cwd = None
    if modes.MODES[c.mode]["agent"] == "opencode":
        cwd = (c.cwd or "").strip() or modes.code_dir(load())
        if not Path(cwd).is_dir():
            raise HTTPException(400, f"Folder not found: {cwd}")
        cwd = str(Path(cwd).resolve())
    s = sessions.get(c.session)
    if s.running:
        raise HTTPException(409, "The chat is still working on the last request. Stop it first.")
    s.running = True  # claim it before the thread starts, so a double-click can't start two turns
    q: queue.Queue = queue.Queue()

    def work():
        try:
            s.run(c.mode, c.message, _clean_history(c.history), cwd, q.put, agent_session=c.agent_session)
        except Exception as e:
            q.put({"type": "error", "message": str(e)[:400]})
        finally:
            q.put(None)

    threading.Thread(target=work, daemon=True, name=f"agent-{c.session[:8]}").start()

    def stream():
        while True:
            try:
                ev = q.get(timeout=15)
            except queue.Empty:
                yield ": ping\n\n"  # keeps the connection open while a tool waits for approval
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
    s = sessions.SESSIONS.get(a.session)
    if not s or not s.resolve(a.call_id, a.decision):
        raise HTTPException(404, "nothing waiting for that")
    return {"ok": True}


class StopIn(BaseModel):
    session: str | None = None
    agent_session: str | None = None
    delete: bool = False  # also delete the Hermes session (the page asks you first)


@router.post("/stop")
def stop(body: StopIn | None = None):
    sid = body.session if body else None
    targets = [sessions.SESSIONS[sid]] if sid in sessions.SESSIONS else list(sessions.SESSIONS.values())
    for s in targets:
        s.stop()
    return {"stopped": len(targets)}


@router.post("/reset")
def reset(body: StopIn):
    sessions.drop(body.session or "")
    if body.delete and body.agent_session:
        try:
            modes.hermes_cli(load(), "sessions", "delete", "--yes", body.agent_session)
        except Exception as e:
            raise HTTPException(502, f"Couldn't delete it in Hermes: {e}")
    return {"ok": True}


@router.get("/hermes")
def hermes_list():
    try:
        return {"sessions": sessions.hermes_sessions(load())}
    except Exception as e:
        return {"sessions": [], "error": str(e)[:300]}


class OpenIn(BaseModel):
    session: str
    agent_session: str
    acp: bool = True  # started over ACP (continue it in place); else read-only via `hermes sessions export`


@router.post("/open")
def open_session(o: OpenIn):
    s = sessions.get(o.session)
    if s.running:
        raise HTTPException(409, "The chat is still working on the last request.")
    try:
        if not o.acp:
            return {"messages": sessions.exported(load(), o.agent_session), "linked": False}
        return {"messages": s.attach(load(), o.agent_session), "linked": True}
    except Exception as e:
        s.close()
        raise HTTPException(502, f"Couldn't open that Hermes session: {str(e)[:300]}")


class RenameIn(BaseModel):
    agent_session: str
    title: str


@router.post("/rename")
def rename(r: RenameIn):
    title = r.title.strip()[:80]
    if not title:
        raise HTTPException(400, "empty title")
    try:
        modes.hermes_cli(load(), "sessions", "rename", r.agent_session, title)
    except Exception as e:
        raise HTTPException(502, f"Couldn't rename it in Hermes: {e}")
    return {"ok": True}


@router.get("/status")
def status():
    cfg = load()
    found = {}
    for agent in ("hermes", "opencode"):
        try:
            found[agent] = bool(modes.command(cfg, agent)[0])
        except FileNotFoundError:
            found[agent] = False
    return {"modes": modes.public(), "default": modes.DEFAULT, "code_dir": modes.code_dir(cfg), "installed": found,
            "running": [s.id for s in sessions.SESSIONS.values() if s.running],
            "agents_open": sum(1 for s in sessions.SESSIONS.values() if s.client and s.client.alive)}
