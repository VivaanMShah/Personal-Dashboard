"""The local model: finding it, small jobs, and the Ideas card that uses it."""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from agent import llm

# Finding and using the local model


def fake_server(owned_by="llamacpp", models=("qwen-q4_0.gguf",)):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps(
                {"object": "list", "data": [{"id": m, "object": "model", "owned_by": owned_by} for m in models]}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_configured_llamacpp_wins():
    srv = fake_server()
    try:
        cfg = {"llamacpp": {"url": f"http://127.0.0.1:{srv.server_port}", "autodetect": False}, "strata": {}}
        f = llm.find(cfg, fresh=True)
        assert f["kind"] == "llamacpp" and f["label"] == "qwen-q4_0.gguf"
    finally:
        srv.shutdown()


def test_autodetect_needs_llamacpp_signature(monkeypatch):
    srv = fake_server(owned_by="someone-else")
    good = fake_server()
    try:
        monkeypatch.setattr(llm, "PORTS", [srv.server_port, good.server_port])
        f = llm.find({"llamacpp": {"autodetect": True}, "strata": {}}, fresh=True)
        assert f["url"].endswith(str(good.server_port))  # other OpenAI-style servers on a port aren't mistaken for it
    finally:
        srv.shutdown()
        good.shutdown()


def test_basalt_only_config_never_scans(monkeypatch):
    good = fake_server()
    try:
        monkeypatch.setattr(llm, "PORTS", [good.server_port])
        assert llm.find({"basalt": {"url": "http://127.0.0.1:1"}}, fresh=True) is None  # no [llamacpp]: no port scan
    finally:
        good.shutdown()


def test_falls_back_to_strata_then_none(monkeypatch):
    monkeypatch.setattr(llm, "PORTS", [])
    st = fake_server(owned_by="strata")
    try:
        f = llm.find({"llamacpp": {}, "strata": {"url": f"http://127.0.0.1:{st.server_port}"}}, fresh=True)
        assert f["kind"] == "strata"
    finally:
        st.shutdown()
    empty = fake_server(models=())
    try:
        assert (
            llm.find({"llamacpp": {}, "strata": {"url": f"http://127.0.0.1:{empty.server_port}"}}, fresh=True) is None
        )
    finally:
        empty.shutdown()


# Ideas card

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent import assistant  # noqa: E402
from agent.llm import _ThinkSplitter  # noqa: E402

GOOD = json.dumps(
    [
        {
            "title": "Start HW 22",
            "text": "Homework #22 is due Fri 3 PM.",
            "kind": "next",
            "action": {"type": "add_task", "title": "Start HW 22", "due": "2026-12-03T18:00", "priority": 1},
        },
        {
            "title": "Weird",
            "text": "Bad action gets dropped.",
            "kind": "bogus",
            "action": {"type": "delete_everything"},
        },
        {"text": "No title is fine", "action": {"type": "add_task", "title": "X", "due": "tomorrow"}},
        {"title": "empty"},
    ]
)


class FakeLocal:
    last_stats = {"secs": 2.5}

    def __init__(self, reply):
        self.reply = reply

    def complete(self, messages, tools=None):
        return {"content": self.reply}


@pytest.fixture(autouse=True)
def tmp_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(assistant, "SUGGEST_FILE", tmp_path / "s.json")
    monkeypatch.setattr(assistant.brief, "digest", lambda snap: "data")


def test_local_first_and_cleaned(monkeypatch):
    monkeypatch.setattr(assistant, "_local", lambda cfg: (FakeLocal("<think>hmm</think>" + GOOD), {"label": "Qwen"}))
    monkeypatch.setattr(assistant.llm, "run", lambda *a, **k: pytest.fail("Claude should not be called"))
    out = assistant.suggestions({}, {}, force=True)
    assert out["source"]["engine"] == "local" and out["source"]["model"] == "Qwen"
    items = out["items"]
    assert len(items) == 3
    assert items[0]["action"]["type"] == "add_task" and items[0]["kind"] == "next"
    assert items[1]["action"] is None and items[1]["kind"] == "next"  # unknown kind/action cleaned
    assert items[2]["action"]["due"] is None  # "tomorrow" isn't a date


def test_falls_back_to_claude_when_no_model(monkeypatch):
    monkeypatch.setattr(assistant, "_local", lambda cfg: None)
    monkeypatch.setattr(assistant.llm, "find_exe", lambda: "claude")
    monkeypatch.setattr(assistant.llm, "run", lambda *a, **k: GOOD)
    out = assistant.suggestions({}, {"ai": {"claude_fallback": True}}, force=True)
    assert out["source"]["engine"] == "claude" and "off" in out["note"]


def test_no_claude_when_fallback_off(monkeypatch):
    monkeypatch.setattr(assistant, "_local", lambda cfg: None)
    monkeypatch.setattr(assistant.llm, "run", lambda *a, **k: pytest.fail("Claude should not be called"))
    out = assistant.suggestions({}, {}, force=True)
    assert out.get("note")


def test_engine_claude_skips_local(monkeypatch):
    monkeypatch.setattr(assistant, "_local", lambda cfg: pytest.fail("local should not be tried"))
    monkeypatch.setattr(assistant.llm, "find_exe", lambda: "claude")
    monkeypatch.setattr(assistant.llm, "run", lambda *a, **k: GOOD)
    assert assistant.suggestions({}, {}, force=True, engine="claude")["source"]["engine"] == "claude"


def test_think_splitter_handles_split_tags():
    sp, out = _ThinkSplitter(), []
    for ch in ["<thi", "nk>plan", "</th", "ink>Answer", " 391"]:
        out += sp.feed(ch)
    out += sp.flush()
    think = "".join(t for k, t in out if k == "think")
    text = "".join(t for k, t in out if k == "text")
    assert think == "plan" and text == "Answer 391"
