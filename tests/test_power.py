"""Agent on/off: the route's guard, and that switches only do what's needed. Nothing real is started or stopped."""
import json

import pytest
from fastapi import HTTPException

from agent import power
from agent.routes import power as route


@pytest.fixture
def calls(monkeypatch):
    c = []
    monkeypatch.setattr(power.modes, "hermes_cli", lambda cfg, *a, **k: c.append(a))
    monkeypatch.setattr(power.process, "start", lambda cfg: c.append("model on"))
    monkeypatch.setattr(power, "_stop_model", lambda cfg: c.append("model off"))
    monkeypatch.setattr(power, "status", lambda cfg: {})
    monkeypatch.setattr(power.time, "sleep", lambda s: None)
    return c


def bot(monkeypatch, state):
    monkeypatch.setattr(power, "bot_status", lambda: {"state": state, "bots": []})


def test_bot_only_acts_when_needed(calls, monkeypatch):
    bot(monkeypatch, "on")
    power.switch({}, "bot", True)
    assert calls == []
    power.switch({}, "bot", False)
    power.switch({}, "bot", False, force=True)
    assert calls == [("gateway", "stop"), ("gateway", "stop", "-y")]
    bot(monkeypatch, "off")
    power.switch({}, "bot", True)
    assert calls[-1] == ("gateway", "start")


def test_one_failure_doesnt_block_the_other(calls, monkeypatch):
    bot(monkeypatch, "off")
    monkeypatch.setattr(power.process, "start", lambda cfg: (_ for _ in ()).throw(ValueError("no start_cmd")))
    r = power.switch({}, "all", True)
    assert r["errors"]["model"] == "no start_cmd" and calls == [("gateway", "start")]


def test_bot_status_checks_the_process(monkeypatch, tmp_path):
    monkeypatch.setattr(power, "_hermes_home", lambda: tmp_path)
    assert power.bot_status()["state"] == "off"
    (tmp_path / "gateway_state.json").write_text(json.dumps(
        {"pid": 5, "gateway_state": "running", "platforms": {"discord": {"state": "connected"}}}))
    monkeypatch.setattr(power.process, "_alive", lambda pid: False)  # stale file after a crash
    assert power.bot_status()["state"] == "off"
    monkeypatch.setattr(power.process, "_alive", lambda pid: True)
    assert power.bot_status()["bots"] == [{"name": "discord", "state": "connected"}]


def test_route_needs_the_header(calls, monkeypatch):
    bot(monkeypatch, "off")
    with pytest.raises(HTTPException) as e:
        route.set_power(route.PowerIn(on=True), x_dash=None)
    assert e.value.status_code == 403 and calls == []
    route.set_power(route.PowerIn(on=True, what="bot"), x_dash="1")
    assert calls == [("gateway", "start")]
    with pytest.raises(ValueError):
        route.PowerIn(on=True, what="pc")
