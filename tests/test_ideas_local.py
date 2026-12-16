"""Ideas: local model first, Claude as fallback, and cleaning of what small models return."""

import json
import sys
from pathlib import Path

import pytest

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
