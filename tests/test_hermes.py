"""The Chat tab's agents (Hermes, OpenCode), saved chats and the dashboard MCP server."""

import threading

import pytest
from fastapi import HTTPException

from agent import mcp_server
from agent.hermes import acp, chat
from agent.hermes import chat as chats_api

# Agents and the MCP server


class FakeClient:
    """Stands in for ACPClient: records requests, plays back `script` updates on session/prompt."""

    instances = []

    def __init__(self, cmd, env=None, cwd=None, on_notify=None, on_request=None):
        self.cmd, self.env, self.cwd = cmd, env, cwd
        self.on_notify, self.on_request = on_notify, on_request
        self.requests, self.alive, self.n = [], True, 0
        self.script = []  # list of updates, or ("permission", params, expected) tuples
        self.load_script = []  # updates replayed by session/load
        self.perm_replies = []
        FakeClient.instances.append(self)

    def start(self):
        return self

    def close(self):
        self.alive = False

    def notify(self, method, params):
        self.requests.append((method, params))

    def request(self, method, params, timeout=None):
        self.requests.append((method, params))
        if method == "session/new":
            self.n += 1
            return {"sessionId": f"s{self.n}"}
        if method == "session/load":
            for u in self.load_script:
                self.on_notify("session/update", {"sessionId": params["sessionId"], "update": u})
            return {}
        if method == "session/prompt":
            if params["prompt"][0]["text"].startswith("/"):
                return {"stopReason": "end_turn"}  # slash commands (/undo) produce nothing here
            for step in self.script:
                if isinstance(step, tuple):
                    self.perm_replies.append(self.on_request("session/request_permission", step[1]))
                else:
                    self.on_notify("session/update", {"sessionId": params["sessionId"], "update": step})
            return {"stopReason": "end_turn", "usage": {"inputTokens": 100, "outputTokens": 20}}
        return {}

    def prompts(self):
        return [p["prompt"][0]["text"] for m, p in self.requests if m == "session/prompt"]


@pytest.fixture
def fake(monkeypatch):
    FakeClient.instances.clear()
    monkeypatch.setattr(chat, "ACPClient", FakeClient)
    monkeypatch.setattr(acp, "command", lambda cfg, agent: ([agent, "acp"], {}))
    monkeypatch.setattr(chat, "load", lambda: {})
    chat.SESSIONS.clear()
    yield FakeClient
    chat.SESSIONS.clear()


def chunk(text, kind="agent_message_chunk"):
    return {"sessionUpdate": kind, "content": {"type": "text", "text": text}}


def run(s, mode, msg, history=None, cwd=None, script=None):
    if script is not None and s.client:
        s.client.script = script
    evs = []
    s.run(mode, msg, history, cwd, evs.append)
    return evs


def test_turn_streams_text_and_reuses_session(fake):
    s = chat.get("c1")
    evs = []
    s.run("chat", "hi", [], None, evs.append)
    c = fake.instances[0]
    assert c.cmd == ["hermes", "acp"]
    assert [e["type"] for e in evs] == ["session", "stats", "done"] and evs[0]["agent_session"] == "s1"
    first = c.prompts()[0]
    assert first.startswith("hi" + chat.CTX_OPEN) and acp.config.personal(acp.BASE) in first and "Mode: Chat" in first
    # reasoning effort set for the mode, edits always ask
    sets = [p for m, p in c.requests if m == "session/set_config_option"]
    assert {"sessionId": "s1", "configId": "reasoning_effort", "value": "low"} in sets
    assert {"sessionId": "s1", "configId": "edit_approval_policy", "value": "ask"} in sets

    c.script = [chunk("Hel"), chunk("lo")]
    evs = run(s, "chat", "again", history=s.history)
    assert [e["delta"] for e in evs if e["type"] == "text"] == ["Hel", "lo"]
    assert c.prompts()[-1] == "again"  # same session, no instruction or replay
    assert s.history[-1] == {"role": "assistant", "content": "Hello"}
    assert len(fake.instances) == 1


def test_edited_history_undoes_in_same_session(fake):
    s = chat.get("c2")
    s.client = None
    run(s, "chat", "first", history=[])
    c = fake.instances[0]
    c.script = [chunk("a1")]
    run(s, "chat", "second", history=s.history)
    # you edit "second": the page keeps turn 1, so Hermes undoes one turn and gets the new text
    keep = s.history[:2]
    c.script = [chunk("a2")]
    run(s, "chat", "second, edited", history=keep)
    assert len([1 for m, p in c.requests if m == "session/new"]) == 1
    assert c.prompts()[-2:] == ["/undo 1", "second, edited"]
    # a page copy that differs from the start: undo everything, replay it
    run(
        s,
        "chat",
        "follow up",
        history=[{"role": "user", "content": "other question"}, {"role": "assistant", "content": "other answer"}],
    )
    assert c.prompts()[-2] == "/undo 2"
    last = c.prompts()[-1]
    assert "Earlier in this conversation" in last and "User: other question" in last and "You: other answer" in last


def test_linked_session_is_reopened_after_restart(fake):
    s = chat.get("c9")
    FakeClient.load = None
    # the chat is linked to Hermes session "h1"; this server has never seen it
    evs = []
    orig = FakeClient.__init__

    def init(self, *a, **k):
        orig(self, *a, **k)
        self.load_script = [
            {
                "sessionUpdate": "user_message_chunk",
                "content": {"type": "text", "text": chat.prompt_text("hello", [acp.BASE])},
            },
            chunk("hi there"),
        ]

    FakeClient.__init__ = init
    try:
        s.run(
            "chat",
            "next",
            [{"role": "user", "content": "hello"}, {"role": "assistant", "content": "hi there"}],
            None,
            evs.append,
            agent_session="h1",
        )
    finally:
        FakeClient.__init__ = orig
    c = fake.instances[0]
    assert ("session/load", {"sessionId": "h1", "cwd": str(chat.ROOT), "mcpServers": acp.mcp_servers()}) in c.requests
    assert not [1 for m, p in c.requests if m == "session/new"]
    assert evs[0] == {"type": "session", "agent_session": "h1"}
    assert c.prompts()[-1].startswith("next" + chat.CTX_OPEN) and "Earlier in this conversation" not in c.prompts()[-1]
    assert not any(e["type"] == "text" for e in evs)  # the replayed history isn't streamed to the page


def test_user_turns_round_trip():
    prompt = chat.prompt_text(
        "q3",
        [
            acp.instruction("chat", "x", first=True),
            chat.REPLAY + "\nVivaan: q1\n\nYou: line one\n\nline two\n\nVivaan: q2\n\nYou: a2",
        ],
    )
    assert chat.user_turns(prompt) == [
        {"role": "user", "content": "q1"},
        {"role": "assistant", "content": "line one\n\nline two"},
        {"role": "user", "content": "q2"},
        {"role": "assistant", "content": "a2"},
        {"role": "user", "content": "q3"},
    ]
    assert chat.user_turns("plain question") == [{"role": "user", "content": "plain question"}]


def test_common_cuts_at_turn_boundary():
    u, a = (lambda t: {"role": "user", "content": t}), (lambda t: {"role": "assistant", "content": t})
    have = [u("q1"), a("a1"), u("q2"), a("a2")]
    assert chat.common(have, have) == 4
    assert chat.common(have, [u("q1"), a("a 1")]) == 2  # whitespace doesn't count
    assert chat.common(have, [u("q1"), a("edited")]) == 0  # an edited reply redoes its turn
    assert chat.common(have, [u("q1"), a("a1"), u("q2 edited")]) == 2


def test_fold_loaded_session():
    msgs = chat.fold(
        [
            {"sessionUpdate": "user_message_chunk", "content": {"type": "text", "text": "what's due?"}},
            chunk("checking", "agent_thought_chunk"),
            {"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "mcp__dashboard__get_tasks"},
            {
                "sessionUpdate": "tool_call_update",
                "toolCallId": "t1",
                "status": "completed",
                "content": [{"type": "content", "content": {"type": "text", "text": "SDP 5"}}],
            },
            chunk("SDP 5 is due"),
            {"sessionUpdate": "user_message_chunk", "content": {"type": "text", "text": "/undo 1"}},
            {"sessionUpdate": "usage_update", "used": 1, "size": 2},
        ]
    )
    assert msgs[0] == {"role": "user", "content": "what's due?"}
    st = msgs[1]["steps"]
    assert st[0] == {"kind": "text", "text": "", "think": "checking"}
    assert st[1] == {"kind": "tool", "id": "t1", "tool": "dashboard: get_tasks", "status": "ok", "result": "SDP 5"}
    assert st[2]["text"] == "SDP 5 is due" and len(msgs) == 2
    assert chat.history_of(msgs) == [
        {"role": "user", "content": "what's due?"},
        {"role": "assistant", "content": "SDP 5 is due"},
    ]


def test_export_messages():
    rows = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "use opencode"},
        {
            "role": "assistant",
            "content": "",
            "reasoning": "hmm",
            "tool_calls": [{"id": "c1", "function": {"name": "terminal", "arguments": '{"command": "ls"}'}}],
        },
        {"role": "tool", "tool_call_id": "c1", "content": "a.txt"},
        {"role": "assistant", "content": "done"},
        {"role": "user", "content": "dropped", "active": 0},
    ]
    msgs = chat.export_messages(rows)
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    st = msgs[1]["steps"]
    assert st[0]["think"] == "hmm" and st[1]["tool"] == "terminal" and st[1]["args"] == {"command": "ls"}
    assert st[1]["result"] == "a.txt" and st[2]["text"] == "done"


def test_hermes_sessions_from_db(tmp_path, monkeypatch):
    import sqlite3

    home = tmp_path / "hermes"
    home.mkdir()
    db = sqlite3.connect(home / "state.db")
    db.execute(
        "create table sessions (id, title, created_source, source, last_activity_at, started_at, message_count, archived, hidden, parent_session_id)"
    )
    db.executemany(
        "insert into sessions values (?,?,?,?,?,?,?,?,?,?)",
        [
            ("a", "From dashboard", "acp", "local", 30, 1, 4, 0, 0, None),
            ("b", "From CLI", "cli", "local", 20, 1, 2, 0, 0, None),
            ("c", "Archived", "cli", "local", 50, 1, 2, 1, 0, None),
            ("d", "Empty", "acp", "acp", 60, 1, 0, 0, 0, None),
            ("e", "Cron", "cron", "cron", 70, 1, 3, 0, 0, None),
            ("f", "Subagent", "cli", "local", 80, 1, 3, 0, 0, "a"),
        ],
    )
    db.commit()
    db.close()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    out = chat.hermes_sessions({})
    assert [(x["id"], x["acp"], x["source"]) for x in out] == [("a", True, "acp"), ("b", False, "cli")]


def test_check_acp_tools(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    home.mkdir()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    cfg = home / "config.yaml"
    cfg.write_text(
        "platform_toolsets:\n  cli: [terminal, file]\n  acp: [memory, skills, web]  # safe\n", encoding="utf-8"
    )
    acp.check_acp_tools("")
    for bad in ("platform_toolsets:\n  cli: [terminal]\n", "platform_toolsets:\n  acp: [web, terminal]\n", "x: 1\n"):
        cfg.write_text(bad, encoding="utf-8")
        with pytest.raises(PermissionError):
            acp.check_acp_tools("")


def test_mode_switch_sends_hint_and_effort(fake):
    s = chat.get("c3")
    run(s, "chat", "a", history=[])
    run(s, "research", "b", history=s.history)
    c = fake.instances[0]
    last = c.prompts()[-1]
    assert "Mode: Research" in last and "grounded-citations" in last and acp.BASE not in last
    assert {"sessionId": "s1", "configId": "reasoning_effort", "value": "medium"} in [
        p for m, p in c.requests if m == "session/set_config_option"
    ]


def test_code_mode_uses_opencode_in_folder(fake, tmp_path):
    s = chat.get("c4")
    run(s, "chat", "a", history=[])
    run(s, "code", "b", history=s.history, cwd=str(tmp_path))
    assert len(fake.instances) == 2 and not fake.instances[0].alive
    oc = fake.instances[1]
    assert oc.cmd == ["opencode", "acp"] and oc.cwd == str(tmp_path)
    assert ("session/new", {"cwd": str(tmp_path), "mcpServers": acp.mcp_servers()}) in oc.requests
    assert str(tmp_path) in oc.prompts()[-1]


def test_tool_events_and_permission_deny(fake):
    s = chat.get("c5")
    run(s, "chat", "warm up", history=[])
    perm = {
        "toolCall": {"toolCallId": "t1", "title": "edit a.py", "rawInput": {"path": "a.py"}},
        "options": [
            {"optionId": "y", "kind": "allow_once"},
            {"optionId": "a", "kind": "allow_always"},
            {"optionId": "n", "kind": "reject_once"},
        ],
    }
    s.client.script = [
        {"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "mcp__editor_dashboard_ab12cd34__get_tasks"},
        ("permission", perm),
        {
            "sessionUpdate": "tool_call_update",
            "toolCallId": "t1",
            "status": "failed",
            "content": [{"type": "content", "content": {"type": "text", "text": "rejected"}}],
        },
        {"sessionUpdate": "usage_update", "used": 500, "size": 1000},
    ]
    evs = []

    def emit(ev):
        evs.append(ev)
        if ev.get("status") == "pending":
            threading.Timer(0.05, lambda: s.resolve("t1", "deny")).start()

    s.run("chat", "do it", s.history, None, emit)
    tools = [e for e in evs if e["type"] == "tool"]
    assert tools[0] == {"type": "tool", "id": "t1", "tool": "dashboard: get_tasks", "status": "running"}
    assert (
        tools[1]["status"] == "pending" and tools[1]["args"] == {"path": "a.py"} and "edit a.py" in tools[1]["reason"]
    )
    assert tools[2]["status"] == "denied"
    assert "status" not in tools[3] and tools[3]["result"] == "rejected"  # stays "denied" on the card
    assert s.client.perm_replies == [{"outcome": {"outcome": "selected", "optionId": "n"}}]
    assert {"type": "context", "used": 500, "size": 1000} in evs


def test_permission_cancelled_on_stop(fake):
    s = chat.get("c6")
    run(s, "chat", "warm up", history=[])
    s.client.script = [
        ("permission", {"toolCall": {"toolCallId": "t9"}, "options": [{"optionId": "y", "kind": "allow_once"}]})
    ]
    s.run(
        "chat",
        "go",
        s.history,
        None,
        lambda ev: ev.get("status") == "pending" and threading.Timer(0.05, s.stop).start(),
    )
    assert s.client.perm_replies == [{"outcome": {"outcome": "cancelled"}}]


def test_other_agent_requests_refused(fake):
    s = chat.get("c7")
    with pytest.raises(Exception):
        s._on_request("fs/write_text_file", {"path": "x"})


def test_error_is_emitted(fake, monkeypatch):
    monkeypatch.setattr(acp, "command", lambda cfg, agent: (_ for _ in ()).throw(FileNotFoundError("no hermes")))
    evs = run(chat.get("c8"), "chat", "hi", history=[])
    assert evs[-1] == {"type": "error", "message": "no hermes"}
    assert not chat.SESSIONS["c8"].running


def test_tool_name():
    assert chat.tool_name("mcp__editor_dashboard_bf9d6458__get_tasks") == "dashboard: get_tasks"
    assert chat.tool_name("mcp__dashboard__get_email") == "dashboard: get_email"
    assert chat.tool_name("write") == "write"


def test_opencode_asks_before_edits_and_commands():
    perms = acp.OPENCODE_PERMS["permission"]
    assert perms["edit"] == perms["bash"] == perms["webfetch"] == "ask"


# ---- dashboard MCP server ----
def test_mcp_server_lists_and_calls():
    tools = mcp_server.offered()
    assert "get_tasks" in tools and "add_task" in tools and "search_dashboard" in tools
    assert "propose_dashboard_change" not in tools  # admin bot only
    assert not {"run_command", "write_file", "read_file"} & set(tools)
    init = mcp_server.handle({"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}, tools)
    assert init["result"]["serverInfo"]["name"] == "dashboard"
    listed = mcp_server.handle({"id": 2, "method": "tools/list"}, tools)["result"]["tools"]
    gt = next(t for t in listed if t["name"] == "get_time")
    assert gt["inputSchema"]["type"] == "object"
    out = mcp_server.handle({"id": 3, "method": "tools/call", "params": {"name": "get_time", "arguments": {}}}, tools)
    assert out["result"]["isError"] is False and out["result"]["content"][0]["text"]
    assert mcp_server.handle({"id": 4, "method": "tools/call", "params": {"name": "nope"}}, tools)["error"]
    assert mcp_server.handle({"method": "notifications/initialized"}, tools) is None


def test_mcp_admin_gets_dashboard_changes(monkeypatch):
    monkeypatch.setenv("DASH_MCP_ROLE", "admin")
    assert "propose_dashboard_change" in mcp_server.offered()


# ---- routes ----
def test_routes_validate(fake, tmp_path):
    from fastapi import HTTPException

    from agent.hermes import chat
    from agent.server import app

    assert {"/api/agent/chat", "/api/agent/approve", "/api/agent/stop", "/api/agent/reset", "/api/agent/status"} <= set(
        app.openapi()["paths"]
    )
    st = chat.status()
    assert [m["id"] for m in st["modes"]] == ["chat", "research", "think", "code"]
    for body in (
        chat.ChatIn(session="x", message="hi", mode="operator"),
        chat.ChatIn(session="x", message="hi", mode="code", cwd=str(tmp_path / "missing")),
        chat.ChatIn(session="x", message="  ", mode="chat"),
    ):
        with pytest.raises(HTTPException) as e:
            chat.chat(body)
        assert e.value.status_code == 400
    with pytest.raises(HTTPException):
        chat.approve(chat.ApproveIn(session="x", call_id="1", decision="approve"))
    chat.get("x").running = True
    with pytest.raises(HTTPException) as e:
        chat.chat(chat.ChatIn(session="x", message="hi"))
    assert e.value.status_code == 409
    assert chat.reset(chat.StopIn(session="x")) == {"ok": True} and "x" not in chat.SESSIONS


# Saved chats


@pytest.fixture
def disk(tmp_path, monkeypatch):
    monkeypatch.setattr(chats_api, "DIR", tmp_path / "chats")
    monkeypatch.setattr(chats_api, "TRASH", tmp_path / "chats" / "deleted")
    return tmp_path


def test_save_list_delete(disk):
    chat = {"id": "abc1", "title": "Plans", "at": 5, "messages": [{"role": "user", "content": "hi", "live": True}]}
    chats_api.save_chat("abc1", dict(chat))
    chats_api.save_chat("abc2", {**chat, "id": "abc2", "at": 9})
    got = chats_api.list_chats()["chats"]
    assert [x["id"] for x in got] == ["abc2", "abc1"]  # newest first
    assert "live" not in got[1]["messages"][0]  # streaming flag isn't stored
    chats_api.delete_chat("abc1")
    assert [x["id"] for x in chats_api.list_chats()["chats"]] == ["abc2"]
    assert list((disk / "chats" / "deleted").glob("abc1-*.json"))  # moved, not erased


def test_rejects_bad_ids(disk):
    with pytest.raises(HTTPException):
        chats_api.save_chat("../x", {"id": "../x", "messages": []})
    with pytest.raises(HTTPException):
        chats_api.save_chat("abc", {"id": "other", "messages": []})


def test_skips_broken_file(disk):
    chats_api.save_chat("ok1", {"id": "ok1", "at": 1, "messages": []})
    (disk / "chats" / "bad1.json").write_text("{half", encoding="utf-8")
    assert [x["id"] for x in chats_api.list_chats()["chats"]] == ["ok1"]
