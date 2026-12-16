"""One dashboard chat <-> one ACP session on Hermes or OpenCode, with its events turned into the Chat tab's.

The page sends its copy of the conversation with every message. If that matches what this session has
seen, only the new message is sent. If not (a server restart, an edit, a regenerate, a delete), a fresh
ACP session is opened and the earlier turns are replayed in the first prompt as a transcript.

Events emitted (same shapes as agent/chat/loop.py, so ChatTab renders them unchanged):
  text/think {delta} · tool {id, tool, args, status: pending|running|ok|error|denied, result}
  context {used, size} · stats {tps, ttft, tokens, secs} · stopped · error {message} · done
"""

import json
import os
import queue
import re
import sqlite3
import threading
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..config import DATA, ROOT, load
from . import acp
from .acp import ACPClient, ACPError

# ---- One dashboard chat <-> one ACP session on Hermes or OpenCode, with its events turned into the Chat tab's.
MAX_AGENTS = 3  # agent processes kept alive at once; the least recently used is closed first
IDLE_SECS = 30 * 60
STATUS = {"pending": "running", "in_progress": "running", "completed": "ok", "failed": "error"}


def _result_text(content) -> str:
    """ACP tool-call content blocks -> readable text."""
    out = []
    for c in content or []:
        if not isinstance(c, dict):
            continue
        if c.get("type") == "content" and isinstance(c.get("content"), dict):
            out.append(str(c["content"].get("text") or ""))
        elif c.get("type") == "diff":
            out.append(f"edit {c.get('path', '')}\n{(c.get('newText') or '')[:1500]}")
        elif c.get("type") == "terminal":
            out.append(f"terminal {c.get('terminalId', '')}")
    return "\n".join(x for x in out if x).strip()[:3000]


def tool_name(name: str) -> str:
    """mcp__editor_dashboard_bf9d6458__get_tasks -> dashboard: get_tasks"""
    m = re.match(r"mcp__(?:\w*?_)?([a-z]+)_[0-9a-f]{6,}__(\w+)$", name or "") or re.match(
        r"mcp__(\w+?)__(\w+)$", name or ""
    )
    return f"{m.group(1)}: {m.group(2)}" if m else name


def _args(raw):
    return raw if isinstance(raw, dict) else ({"input": raw} if raw not in (None, "", {}) else {})


REPLAY = "Earlier in this conversation:"
# Your message goes first and the dashboard's context after it, so Hermes titles the session from what you asked.
CTX_OPEN, CTX_CLOSE = "\n\n<dashboard-context>\n", "\n</dashboard-context>"


def tool_event(u: dict) -> dict | None:
    """An ACP tool_call / tool_call_update -> a Chat tab tool event."""
    cid = str(u.get("toolCallId") or "")
    if not cid:
        return None
    first = u.get("sessionUpdate") == "tool_call"
    ev = {"type": "tool", "id": cid}
    if u.get("title"):
        ev["tool"] = tool_name(u["title"])
    elif first:
        ev["tool"] = u.get("kind") or "tool"
    if first:
        ev["status"] = "running"
    if u.get("rawInput") is not None:
        ev["args"] = _args(u["rawInput"])
    if u.get("status"):
        ev["status"] = STATUS.get(u["status"], u["status"])
    res = _result_text(u.get("content"))
    if not res and u.get("rawOutput") is not None and u.get("status") in ("completed", "failed"):
        res = str(u["rawOutput"])[:3000]
    if res:
        ev["result"] = res
    return ev


def prompt_text(message: str, context: list[str]) -> str:
    """What's sent to the agent: your message, then any dashboard context (intro, mode hint, replayed turns)."""
    if not context:
        return message
    return (
        message
        + CTX_OPEN
        + "Your instructions from the dashboard (Vivaan's message is above):\n\n"
        + "\n\n".join(context)
        + CTX_CLOSE
    )


def user_turns(text: str) -> list[dict]:
    """A prompt from prompt_text() back into the turns it stands for (replayed turns first, then the message)."""
    msg, sep, ctx = text.partition(CTX_OPEN)
    if not sep:
        return [{"role": "user", "content": text}]
    ctx = ctx.rsplit(CTX_CLOSE, 1)[0]
    out = []
    i = ctx.find(REPLAY + "\n")
    if i >= 0:
        for part in re.split(r"\n\n(?=(?:Vivaan|You): )", ctx[i + len(REPLAY) + 1 :]):
            who, _, said = part.partition(": ")
            if who in ("Vivaan", "You") and said:
                out.append({"role": "user" if who == "Vivaan" else "assistant", "content": said})
    out.append({"role": "user", "content": msg})
    return out


def fold(updates: list[dict]) -> list[dict]:
    """A loaded session's replayed updates -> Chat tab messages ({role, content} / {role, steps})."""
    msgs, said = [], []

    def flush():
        if said:
            text = "".join(said).strip()
            said.clear()
            if text and not text.startswith("/"):  # slash commands (/undo, /title) aren't part of the chat
                for t in user_turns(text):
                    msgs.append(t)

    def steps():
        if not msgs or msgs[-1]["role"] != "assistant" or "steps" not in msgs[-1]:
            msgs.append({"role": "assistant", "steps": []})
        return msgs[-1]["steps"]

    for u in updates:
        kind = u.get("sessionUpdate")
        if kind == "user_message_chunk":
            c = u.get("content") or {}
            said.append(c.get("text") or "" if isinstance(c, dict) else "")
            continue
        flush()
        if kind in ("agent_message_chunk", "agent_thought_chunk"):
            c = u.get("content") or {}
            text = c.get("text") if isinstance(c, dict) else None
            if not text:
                continue
            st = steps()
            if not st or st[-1]["kind"] != "text":
                st.append({"kind": "text", "text": "", "think": ""})
            st[-1]["text" if kind == "agent_message_chunk" else "think"] += text
        elif kind in ("tool_call", "tool_call_update"):
            ev = tool_event(u)
            if not ev:
                continue
            ev.pop("type")
            st = steps()
            old = next((x for x in st if x["kind"] == "tool" and x["id"] == ev["id"]), None)
            if old:
                old.update(ev)
            else:
                st.append({"kind": "tool", **ev})
    flush()
    for m in msgs:
        if "steps" in m:
            m["steps"] = [x for x in m["steps"] if x["kind"] != "text" or x["text"] or x["think"]]
            for x in m["steps"]:
                if x["kind"] == "text":
                    x["text"] = x["text"].strip()
    return msgs


def history_of(msgs: list[dict]) -> list[dict]:
    """Chat tab messages -> [{role, content}] (an assistant reply = its text steps)."""
    out = []
    for m in msgs:
        text = m.get("content")
        if text is None:
            text = "\n\n".join(x["text"] for x in m.get("steps", []) if x["kind"] == "text").strip()
        if text:
            out.append({"role": m["role"], "content": text})
    return out


def _key(h: dict):
    return h["role"], re.sub(r"\s+", "", h["content"])


def common(have: list[dict], want: list[dict]) -> int:
    """How many of `have`'s messages can stay: the shared start, cut back to a turn boundary."""
    i = 0
    while i < min(len(have), len(want)) and _key(have[i]) == _key(want[i]):
        i += 1
    while 0 < i < len(have) and have[i]["role"] != "user":
        i -= 1  # the reply to a kept question changed: redo that whole turn
    return i


class AgentSession:
    def __init__(self, sid: str):
        self.id = sid
        self.mode = None  # mode of the last turn
        self.agent = None  # "hermes" | "opencode"
        self.cwd = None
        self.client: ACPClient | None = None
        self.acp_id = None  # ACP sessionId
        self.history: list[dict] = []  # [{role, content}] as the agent has seen it
        self.running = False
        self.used = 0.0  # time.time() of last use
        self.pending: dict[str, dict] = {}  # call_id -> {event, options, decision}
        self.denied: set[str] = set()  # calls you denied (the agent's later "failed" update shouldn't relabel them)
        self.emit = lambda ev: None
        self._turn_text: list[str] = []
        self._first_token = None
        self._started = 0.0
        self._collect: list | None = None  # updates gathered silently (session/load, /undo)

    # ---- process / session ----
    def _start(self, cfg, agent: str, cwd: str):
        """Make sure the right agent process is running for `cwd`."""
        if not (self.client and self.client.alive and self.agent == agent and self.cwd == cwd):
            self.close()
            cmd, env = acp.command(cfg, agent)
            self.client = ACPClient(
                cmd, env=env, cwd=cwd, on_notify=self._on_notify, on_request=self._on_request
            ).start()
            self.client.request(
                "initialize",
                {
                    "protocolVersion": 1,
                    "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
                },
                timeout=90,
            )
        self.agent, self.cwd = agent, cwd

    def _new(self):
        r = self.client.request("session/new", {"cwd": self.cwd, "mcpServers": acp.mcp_servers()}, timeout=120)
        self.acp_id = r.get("sessionId")
        if not self.acp_id:
            raise ACPError("the agent didn't return a session id")
        self.history, self.mode = [], None
        if self.agent == "hermes":
            self._set("edit_approval_policy", "ask")

    def attach(self, cfg, agent_session: str) -> list[dict]:
        """Open an existing Hermes session (made here, in the Hermes CLI, Discord...). Returns its messages."""
        self._start(cfg, "hermes", str(ROOT))
        self.acp_id = agent_session  # before loading: updates for other session ids are ignored
        self._collect = []
        try:
            self.client.request(
                "session/load",
                {"sessionId": agent_session, "cwd": str(ROOT), "mcpServers": acp.mcp_servers()},
                timeout=120,
            )
        finally:
            updates, self._collect = self._collect, None
        self.acp_id, self.mode = agent_session, None
        msgs = fold(updates)
        self.history = history_of(msgs)
        self._set("edit_approval_policy", "ask")
        return msgs

    def _quiet(self, text: str):
        """Send a slash command (e.g. /undo 2) without showing its output."""
        self._collect = []
        try:
            self.client.request(
                "session/prompt", {"sessionId": self.acp_id, "prompt": [{"type": "text", "text": text}]}, timeout=120
            )
        finally:
            self._collect = None

    def _set(self, option: str, value: str):
        try:
            self.client.request(
                "session/set_config_option", {"sessionId": self.acp_id, "configId": option, "value": value}, timeout=30
            )
        except ACPError:
            pass  # an older agent without that option: carry on with its default

    def close(self):
        if self.client:
            self.client.close()
        self.client, self.acp_id = None, None

    # ---- a turn ----
    def run(
        self,
        mode: str,
        message: str,
        page_history: list[dict] | None,
        cwd: str | None,
        emit,
        agent_session: str | None = None,
    ):
        """One message. `agent_session` is the Hermes session this chat is linked to (kept by the page)."""
        cfg = load()
        mode = mode if mode in acp.MODES else acp.DEFAULT
        m = acp.MODES[mode]
        agent = m["agent"]
        cwd = (cwd or acp.code_dir(cfg)) if agent == "opencode" else str(ROOT)
        self.emit, self.running, self.used = emit, True, time.time()
        self._turn_text, self._first_token, self._started = [], None, time.time()
        try:
            history = page_history if page_history is not None else self.history
            first = not (
                self.client
                and self.client.alive
                and self.acp_id
                and self.agent == agent
                and self.cwd == cwd
                and (agent != "hermes" or not agent_session or agent_session == self.acp_id)
            )
            if first:
                attached = False
                if agent == "hermes" and agent_session:
                    try:
                        self.attach(cfg, agent_session)
                        attached = True
                    except ACPError:
                        pass  # deleted in Hermes, or never saved: start a new one
                if not attached:
                    self._start(cfg, agent, cwd)
                    self._new()
            if agent == "hermes":
                emit({"type": "session", "agent_session": self.acp_id})
            # line the agent's copy up with the page's: undo turns the page no longer has, replay what it has new
            keep = common(self.history, history)
            undo = sum(1 for h in self.history[keep:] if h["role"] == "user")
            if undo and agent == "hermes":
                self._quiet(f"/undo {undo}")
            elif undo:  # OpenCode can't undo: start over and replay the whole conversation
                self._new()
                first, keep = True, 0
            self.history = self.history[:keep]
            extra = history[keep:]
            parts = []
            if first or mode != self.mode:
                if agent == "hermes":
                    self._set("reasoning_effort", m["effort"])
                else:
                    self._set("mode", m.get("opencode_mode", "build"))
                parts.append(acp.instruction(mode, cwd, first=first))
            if extra:
                parts.append(
                    REPLAY
                    + "\n"
                    + "\n\n".join(f"{'Vivaan' if h['role'] == 'user' else 'You'}: {h['content']}" for h in extra)
                )
            self.mode = mode
            r = self.client.request(
                "session/prompt",
                {"sessionId": self.acp_id, "prompt": [{"type": "text", "text": prompt_text(message, parts)}]},
                timeout=None,
            )
            reply = "".join(self._turn_text).strip()
            self.history = list(history) + [
                {"role": "user", "content": message},
                {"role": "assistant", "content": reply},
            ]
            usage = r.get("usage") or {}
            secs = time.time() - self._started
            out = usage.get("outputTokens") or 0
            gen = secs - (self._first_token or 0)
            emit(
                {
                    "type": "stats",
                    "tokens": out,
                    "secs": round(secs, 1),
                    "ttft": round(self._first_token, 2) if self._first_token is not None else None,
                    "tps": round(out / gen, 1) if out and gen > 0.2 else None,
                }
            )
            emit({"type": "stopped"} if r.get("stopReason") == "cancelled" else {"type": "done"})
        except Exception as e:
            if not (self.client and self.client.alive):
                self.close()
            emit({"type": "error", "message": str(e)[:400]})
        finally:
            self.running, self.used = False, time.time()
            self._cancel_pending()

    def stop(self):
        if self.running and self.client and self.acp_id:
            try:
                self.client.notify("session/cancel", {"sessionId": self.acp_id})
            except ACPError:
                pass
        self._cancel_pending()

    # ---- approvals ----
    def resolve(self, call_id: str, decision: str) -> bool:
        p = self.pending.get(call_id)
        if not p:
            return False
        p["decision"] = decision
        p["event"].set()
        return True

    def _cancel_pending(self):
        for p in list(self.pending.values()):
            p["event"].set()

    def _on_request(self, method: str, params: dict):
        if method != "session/request_permission":
            raise ACPError(f"{method} is not allowed from the dashboard")
        call = params.get("toolCall") or {}
        cid = str(call.get("toolCallId") or f"perm{time.time_ns()}")
        options = params.get("options") or []
        slot = self.pending[cid] = {"event": threading.Event(), "decision": None}
        ev = {
            "type": "tool",
            "id": cid,
            "status": "pending",
            "reason": f"Wants to: {call['title']}" if call.get("title") else "Asks before running",
        }
        if call.get("rawInput") is not None:
            ev["args"] = _args(call["rawInput"])
        self.emit(ev)
        slot["event"].wait()  # Approve / Deny on the page, or Stop
        self.pending.pop(cid, None)
        decision = slot["decision"]
        if decision is None:
            return {"outcome": {"outcome": "cancelled"}}
        want = {
            "approve": ["allow_once", "allow_always"],
            "approve_all": ["allow_always", "allow_once"],
            "deny": ["reject_once", "reject_always"],
        }[decision]
        pick = next((o for k in want for o in options if o.get("kind") == k), None)
        if not pick:
            return {"outcome": {"outcome": "cancelled"}}
        if decision == "deny":
            self.denied.add(cid)
        self.emit({"type": "tool", "id": cid, "status": "denied" if decision == "deny" else "running", "reason": ""})
        return {"outcome": {"outcome": "selected", "optionId": pick["optionId"]}}

    # ---- streaming updates ----
    def _on_notify(self, method: str, params: dict):
        if method != "session/update" or params.get("sessionId") not in (None, self.acp_id):
            return
        u = params.get("update") or {}
        if self._collect is not None:  # loading a session or running /undo: keep it off the page
            self._collect.append(u)
            return
        kind = u.get("sessionUpdate")
        if kind in ("agent_message_chunk", "agent_thought_chunk"):
            c = u.get("content") or {}
            text = c.get("text") if isinstance(c, dict) else None
            if not text:
                return
            if self._first_token is None:
                self._first_token = time.time() - self._started
            if kind == "agent_message_chunk":
                self._turn_text.append(text)
                self.emit({"type": "text", "delta": text})
            else:
                self.emit({"type": "think", "delta": text})
        elif kind in ("tool_call", "tool_call_update"):
            ev = tool_event(u)
            if not ev:
                return
            cid = ev["id"]
            if "status" in ev and (cid in self.pending or cid in self.denied):
                del ev["status"]
            self.emit(ev)
        elif kind == "session_info_update" and u.get("title"):
            self.emit({"type": "title", "title": str(u["title"])[:80]})
        elif kind == "usage_update" and u.get("used") is not None:
            self.emit({"type": "context", "used": u.get("used"), "size": u.get("size")})


# ---- the registry of sessions ----
SESSIONS: dict[str, AgentSession] = {}


def get(sid: str) -> AgentSession:
    if sid not in SESSIONS:
        SESSIONS[sid] = AgentSession(sid)
    _trim(keep=sid)
    return SESSIONS[sid]


def _trim(keep: str):
    """Close idle agent processes: any idle > IDLE_SECS, then the oldest past MAX_AGENTS."""
    now = time.time()
    live = [s for s in SESSIONS.values() if s.client and not s.running and s.id != keep]
    for s in live:
        if now - s.used > IDLE_SECS:
            s.close()
    live = sorted((s for s in live if s.client), key=lambda s: s.used)
    while len(live) + 1 > MAX_AGENTS and live:
        live.pop(0).close()


def drop(sid: str):
    s = SESSIONS.pop(sid, None)
    if s:
        s.stop()
        s.close()


# ---- Hermes' own session list (so the Chat tab and Hermes show the same chats) ----
# Hermes' ACP can only list and reopen sessions started over ACP (the dashboard's), so the list comes from its
# session database (read-only) and other sessions (CLI, Discord, WhatsApp...) are read with `hermes sessions export`.
HIDDEN_SOURCES = {"cron", "webhook", "push", "kanban", "tool", "one-shot"}  # `hermes sessions list` hides these too


def _state_db(cfg) -> Path:
    profile = (cfg.get("agents") or {}).get("hermes_profile", "")
    home = Path(os.path.expandvars(r"%LOCALAPPDATA%\hermes"))
    return (home / "profiles" / profile if profile else home) / "state.db"


def hermes_sessions(cfg) -> list[dict]:
    """Hermes' sessions, newest first: [{id, title, source, acp, updated}] (acp = can be continued in place)."""
    db = sqlite3.connect(f"file:{_state_db(cfg)}?mode=ro", uri=True, timeout=5)
    try:
        cols = {r[1] for r in db.execute("pragma table_info(sessions)")}
        want = [
            c
            for c in (
                "id",
                "title",
                "created_source",
                "source",
                "last_activity_at",
                "started_at",
                "message_count",
                "archived",
                "hidden",
                "parent_session_id",
            )
            if c in cols
        ]
        rows = [dict(zip(want, r)) for r in db.execute(f"select {', '.join(want)} from sessions")]
    finally:
        db.close()
    out = []
    for r in rows:
        src = r.get("created_source") or r.get("source") or "?"
        if (
            not r.get("message_count")
            or r.get("archived")
            or r.get("hidden")
            or r.get("parent_session_id")
            or src in HIDDEN_SOURCES
        ):
            continue
        out.append(
            {
                "id": r["id"],
                "title": r.get("title") or "Untitled",
                "source": src,
                "acp": src == "acp",
                "updated": r.get("last_activity_at") or r.get("started_at") or 0,
            }
        )
    out.sort(key=lambda x: float(x["updated"] or 0), reverse=True)
    return out


def exported(cfg, session_id: str) -> list[dict]:
    """A non-ACP Hermes session's conversation (via `hermes sessions export`) as Chat tab messages."""
    raw = acp.hermes_cli(cfg, "sessions", "export", "--format", "jsonl", "--session-id", session_id, "-")
    row = next((json.loads(l) for l in raw.splitlines() if l.strip().startswith("{")), None)
    if not row:
        raise ACPError("Hermes has no session with that id")
    return export_messages(row.get("messages") or [])


def _text(content) -> str:
    if isinstance(content, list):
        return "".join(c.get("text", "") for c in content if isinstance(c, dict))
    return str(content or "")


def export_messages(rows: list[dict]) -> list[dict]:
    """Hermes' stored (OpenAI-style) messages -> Chat tab messages."""
    msgs, tools = [], {}
    for r in rows:
        if r.get("active") in (0, "0", False):
            continue  # dropped from the conversation (undone, refused...)
        role = r.get("role")
        if role == "user":
            text = _text(r.get("content")).strip()
            if text and not text.startswith("/"):
                msgs.extend(user_turns(text))
        elif role == "assistant":
            if not msgs or msgs[-1]["role"] != "assistant" or "steps" not in msgs[-1]:
                msgs.append({"role": "assistant", "steps": []})
            st = msgs[-1]["steps"]
            think, text = str(r.get("reasoning") or r.get("reasoning_content") or ""), _text(r.get("content")).strip()
            if think or text:
                st.append({"kind": "text", "text": text, "think": think})
            calls = r.get("tool_calls")
            if isinstance(calls, str):
                try:
                    calls = json.loads(calls)
                except ValueError:
                    calls = []
            for c in calls or []:
                fn = c.get("function") or {}
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except (ValueError, TypeError):
                    args = {"input": fn.get("arguments")}
                step = {
                    "kind": "tool",
                    "id": str(c.get("id") or len(tools)),
                    "tool": tool_name(fn.get("name") or "tool"),
                    "args": _args(args),
                    "status": "ok",
                }
                tools[step["id"]] = step
                st.append(step)
        elif role == "tool":
            step = tools.get(str(r.get("tool_call_id")))
            if step:
                step["result"] = _text(r.get("content"))[:3000]
    return msgs


# ---- HTTP routes for the Chat tab's Hermes / OpenCode acp. Mounted at /api/agent.
router = APIRouter(prefix="/api/agent")


class ChatIn(BaseModel):
    session: str
    message: str
    mode: str = acp.DEFAULT
    cwd: str | None = None  # Code mode's folder
    agent_session: str | None = None  # the Hermes session this chat is linked to
    history: list | None = None  # the conversation as the page has it


def _clean_history(h):
    if h is None:
        return None
    return [
        {"role": m["role"], "content": str(m.get("content") or "")}
        for m in h
        if isinstance(m, dict) and m.get("role") in ("user", "assistant") and m.get("content")
    ]


@router.post("/chat")
def chat(c: ChatIn):
    if c.mode not in acp.MODES:
        raise HTTPException(400, f"unknown mode {c.mode}")
    if not c.message.strip():
        raise HTTPException(400, "empty message")
    cwd = None
    if acp.MODES[c.mode]["agent"] == "opencode":
        cwd = (c.cwd or "").strip() or acp.code_dir(load())
        if not Path(cwd).is_dir():
            raise HTTPException(400, f"Folder not found: {cwd}")
        cwd = str(Path(cwd).resolve())
    s = get(c.session)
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

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )


class ApproveIn(BaseModel):
    session: str
    call_id: str
    decision: str  # approve | deny | approve_all


@router.post("/approve")
def approve(a: ApproveIn):
    if a.decision not in ("approve", "deny", "approve_all"):
        raise HTTPException(400, "bad decision")
    s = SESSIONS.get(a.session)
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
    targets = [SESSIONS[sid]] if sid in SESSIONS else list(SESSIONS.values())
    for s in targets:
        s.stop()
    return {"stopped": len(targets)}


@router.post("/reset")
def reset(body: StopIn):
    drop(body.session or "")
    if body.delete and body.agent_session:
        try:
            acp.hermes_cli(load(), "sessions", "delete", "--yes", body.agent_session)
        except Exception as e:
            raise HTTPException(502, f"Couldn't delete it in Hermes: {e}")
    return {"ok": True}


@router.get("/hermes")
def hermes_list():
    try:
        return {"sessions": hermes_sessions(load())}
    except Exception as e:
        return {"sessions": [], "error": str(e)[:300]}


class OpenIn(BaseModel):
    session: str
    agent_session: str
    acp: bool = True  # started over ACP (continue it in place); else read-only via `hermes sessions export`


@router.post("/open")
def open_session(o: OpenIn):
    s = get(o.session)
    if s.running:
        raise HTTPException(409, "The chat is still working on the last request.")
    try:
        if not o.acp:
            return {"messages": exported(load(), o.agent_session), "linked": False}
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
        acp.hermes_cli(load(), "sessions", "rename", r.agent_session, title)
    except Exception as e:
        raise HTTPException(502, f"Couldn't rename it in Hermes: {e}")
    return {"ok": True}


@router.get("/status")
def status():
    cfg = load()
    found = {}
    for agent in ("hermes", "opencode"):
        try:
            found[agent] = bool(acp.command(cfg, agent)[0])
        except FileNotFoundError:
            found[agent] = False
    return {
        "modes": acp.public(),
        "default": acp.DEFAULT,
        "code_dir": acp.code_dir(cfg),
        "installed": found,
        "running": [s.id for s in SESSIONS.values() if s.running],
        "agents_open": sum(1 for s in SESSIONS.values() if s.client and s.client.alive),
    }


# ---- Chat tab history on disk: one JSON file per chat in data/chats/, so chats survive a browser reset or a restart.
DIR = DATA / "chats"
TRASH = DIR / "deleted"
ID = re.compile(r"^[a-z0-9]{1,24}$")
MAX_BYTES = 5_000_000
chats_router = APIRouter()


def _path(cid):
    if not ID.match(cid or ""):
        raise HTTPException(400, "bad chat id")
    return DIR / f"{cid}.json"


def all_chats():
    out = []
    for f in DIR.glob("*.json"):
        try:
            c = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(c, dict) and c.get("id") == f.stem:
                out.append(c)
        except Exception:
            continue  # a half-written or hand-edited file: skip it rather than break the tab
    return sorted(out, key=lambda c: c.get("at") or 0, reverse=True)


@chats_router.get("/api/chats")
def list_chats():
    return {"chats": all_chats(), "deleted": deleted_ids()}


def deleted_ids():
    """Ids in the trash (files are named <id>-<time>.json) that have no live file again."""
    ids = {f.stem.rsplit("-", 1)[0] for f in TRASH.glob("*.json")} if TRASH.exists() else set()
    return sorted(i for i in ids if not (DIR / f"{i}.json").exists())


@chats_router.put("/api/chats/{cid}")
def save_chat(cid: str, chat: dict):
    p = _path(cid)
    if chat.get("id") != cid or not isinstance(chat.get("messages"), list):
        raise HTTPException(400, "chat must have this id and a messages list")
    chat["messages"] = [{k: v for k, v in m.items() if k != "live"} for m in chat["messages"] if isinstance(m, dict)]
    body = json.dumps(chat, ensure_ascii=False)
    if len(body.encode()) > MAX_BYTES:
        raise HTTPException(413, "chat too large")
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(body, encoding="utf-8")
    os.replace(tmp, p)  # whole file or nothing, even if the server stops mid-write
    return {"ok": True, "saved": time.time()}


@chats_router.delete("/api/chats/{cid}")
def delete_chat(cid: str):
    p = _path(cid)
    if p.exists():
        TRASH.mkdir(parents=True, exist_ok=True)
        os.replace(p, TRASH / f"{cid}-{int(time.time())}.json")
    return {"ok": True}
