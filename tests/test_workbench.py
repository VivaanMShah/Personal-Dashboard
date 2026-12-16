"""History layer, decision inbox, journal, options math, signal rules, self-edit guards."""

from datetime import datetime, timedelta

import pandas as pd
import pytest


def test_history_iso_and_search(tmp_path, monkeypatch):
    from agent import history

    monkeypatch.setattr(history, "DB", tmp_path / "h.db", raising=False)
    monkeypatch.setattr(history, "_conn", None, raising=False)
    assert history.iso("Mon, 07 Dec 2026 15:00:00 GMT").startswith("2026-12-0")
    assert history.iso("2026-12-01T10:00:00") == "2026-12-01T10:00:00"
    assert history.iso("not a date")[:4].isdigit()


def test_decisions_flow(tmp_path, monkeypatch):
    from agent import decisions

    monkeypatch.setattr(decisions, "DIR", tmp_path)
    now = datetime(2026, 12, 8, 9)
    d = decisions.create(
        "idea_review", "7-x", "Review NVDA", "why", [{"id": "keep", "label": "Keep"}], now=now, notify=False
    )
    assert decisions.create("idea_review", "7-x", "dup", "", [], now=now, notify=False) is None
    decisions.create(
        "task_stale", "1-y", "Old", "w", [{"id": "ok", "label": "Ok"}], now=now - timedelta(hours=1), notify=False
    )
    assert [x["id"] for x in decisions.all_decisions("open")][0] == d["id"]  # newest first
    r = decisions.decide(d["id"], "keep", now)
    assert r["status"] == "done" and r["result"] == "Keep"
    with pytest.raises(ValueError):
        decisions.decide("task_stale-1-y", "nope", now)
    with pytest.raises(KeyError):
        decisions.get("../../etc")


def test_signed_links_roundtrip():
    from agent import alerts

    t = alerts.sign({"d": "a", "o": "b"}, days=1)
    assert alerts.verify(t)["d"] == "a"
    assert alerts.verify(t[:-3] + "xyz") is None
    assert alerts.verify(alerts.sign({"d": "a"}, days=-1)) is None


def test_journal_report_vs_bench(tmp_path, monkeypatch):
    from agent import journal

    store = {}
    monkeypatch.setattr(journal.market, "read", lambda f, d: store.get(f, d))
    monkeypatch.setattr(journal.market, "write", lambda f, v: store.__setitem__(f, v))
    monkeypatch.setattr(journal, "_prices", lambda s: {"NVDA": 100.0, "SPY": 500.0})
    monkeypatch.setattr(journal, "_close_decision", lambda s: None)
    journal.save_entry({"symbol": "NVDA", "thesis": "AI capex keeps growing", "conviction": 4})
    rep = journal.report({"NVDA": 120.0, "SPY": 510.0})
    row = rep["rows"][0]
    assert row["return_pct"] == 20.0 and row["bench_pct"] == 2.0 and row["vs_bench"] == 18.0
    assert rep["by_conviction"] == {4: 18.0}
    with pytest.raises(ValueError):
        journal.save_entry({"symbol": "NVDA", "thesis": ""})


def test_journal_check_flags_broken(monkeypatch):
    from agent import alerts, journal

    st = {
        "journal.json": {
            "entries": {
                "RKLB": {
                    "symbol": "RKLB",
                    "thesis": "Neutron launches on time",
                    "status": "active",
                    "created": "2026-12-01T00:00:00",
                    "checks": [],
                }
            },
            "skipped": [],
        }
    }
    monkeypatch.setattr(journal.market, "read", lambda f, d: st.get(f, d))
    monkeypatch.setattr(journal.market, "write", lambda f, v: st.__setitem__(f, v))
    monkeypatch.setattr(
        alerts,
        "load_state",
        lambda: {
            "history": [
                {
                    "kind": "stocks",
                    "key": "k1",
                    "at": "2026-12-05T10:00:00",
                    "title": "RKLB delays Neutron to 2028",
                    "message": "",
                },
                {"kind": "stocks", "key": "k2", "at": "2026-12-05T10:00:00", "title": "NVDA up 3%", "message": ""},
            ]
        },
    )
    pushed = []
    monkeypatch.setattr(alerts, "push", lambda a, *x, **k: pushed.append(a))
    new = journal.check(judge_fn=lambda e, ev, cfg: {"verdict": "broken", "why": "delay"})
    assert [n["symbol"] for n in new] == ["RKLB"] and pushed and "RKLB" in pushed[0]["title"]
    assert journal.check(judge_fn=lambda *a: 1 / 0) == []  # already checked


def test_options_math():
    from agent.invest import signals

    c = signals.bs_price(100, 100, 0.5, 0.04, 0.4)
    assert abs(signals.implied_vol(c, 100, 100, 0.5, 0.04) - 0.4) < 1e-4
    assert 0.3 < signals.prob_above(100, 110, 0.5, 0.04, 0.4) < 0.45
    assert signals.pick_expiry(["2027-01-15", "2027-03-19"], "2027-02-01") == "2027-03-19"
    calls = [
        {"strike": k, "bid": max(100 - k, 0) + 3, "ask": max(100 - k, 0) + 3.4, "lastPrice": 0}
        for k in (90, 100, 110, 120)
    ]
    puts = [
        {"strike": k, "bid": max(k - 100, 0) + 3, "ask": max(k - 100, 0) + 3.4, "lastPrice": 0}
        for k in (90, 100, 110, 120)
    ]
    r = signals.thesis(
        "ABC",
        120,
        chain={"expiry": "2027-03-19", "spot": 100.0, "calls": calls, "puts": puts, "at": "x"},
        today=datetime(2026, 12, 8).date(),
    )
    assert r["expected_move"] == 6.4 and r["contract"]["type"] == "call" and 0 <= r["prob_above"] <= 100


def _df(closes):
    idx = pd.date_range("2024-01-01", periods=len(closes), freq="B")
    return pd.DataFrame(
        {"Open": closes, "High": closes, "Low": closes, "Close": closes, "Volume": [1e6] * len(closes)}, index=idx
    )


def test_signal_rules_validate_and_backtest():
    from agent.invest import signals

    with pytest.raises(ValueError):
        signals.validate({"name": "x", "when": [{"a": "__import__", "op": "<", "b": 1}]})
    with pytest.raises(ValueError):
        signals.validate({"name": "x", "when": [{"a": "close", "op": "<", "b": "os.system"}]})
    closes = [100 + (i % 20) for i in range(300)]
    data = {"AAA": _df(closes), "SPY": _df([400 + i * 0.1 for i in range(300)])}
    bt = signals.backtest(
        {"name": "dip", "when": [{"a": "close", "op": "crosses_below", "b": "sma20"}], "hold": 5, "symbols": ["AAA"]},
        data=data,
    )
    assert bt["signal"]["n"] > 0 and bt["baseline"]["n"] > 0 and isinstance(bt["signal"]["avg"], float)


def test_selfedit_guards(tmp_path):
    from agent import selfedit

    assert selfedit._inside(tmp_path, {"filePath": str(tmp_path / "a.py")})
    assert not selfedit._inside(tmp_path, {"filePath": "C:/Windows/x.py"})
    assert not selfedit._inside(tmp_path, {"filePath": "../../outside.py"})
    assert not selfedit._inside(tmp_path, {"path": "a/../../outside.py"})
    assert selfedit._inside(tmp_path, {"content": "see ../README", "filePath": "web-next/x.jsx"})
    with pytest.raises(KeyError):
        selfedit.get("../x")
    with pytest.raises(ValueError):
        selfedit.propose("hi")


def test_focus_holds_and_releases_alerts(tmp_path, monkeypatch):
    from agent import alerts, focus

    monkeypatch.setattr(focus, "FILE", tmp_path / "f.json")
    monkeypatch.setattr(focus, "_toasts", lambda v: 1)
    monkeypatch.setattr(focus, "_minimize", lambda on: None)
    monkeypatch.setattr(focus, "_arm", lambda s: None)
    sent, toasts = [], []
    monkeypatch.setattr(alerts, "send", lambda a, cfg, now, *x: sent.append(a["title"]))
    monkeypatch.setattr(alerts, "toast", lambda *a, **k: toasts.append(a[0]))
    monkeypatch.setattr(focus, "routines_cfg", lambda: {})
    import agent.history as h

    monkeypatch.setattr(h, "add", lambda *a, **k: None)
    now = datetime(2026, 12, 8, 10)
    s = focus.start("Write essay", 25, {"close": False}, cfg={}, now=now)
    assert "windows minimized" in s["did"] and focus.active(now + timedelta(minutes=5))
    assert focus.hold({"kind": "breaking", "title": "news"}, now)
    assert not focus.hold({"kind": "due", "title": "deadline"}, now)  # urgent ones still go out
    done = focus.stop(completed=True, now=now + timedelta(minutes=25))
    assert done["done_minutes"] == 25 and sent == ["news"] and toasts == ["Focus done"] and focus.state() is None
    with pytest.raises(ValueError):
        focus.start("x", 0, cfg={})


def test_research_markers_and_prompt():
    from agent import research

    ctx = {
        "type": "ticker",
        "symbol": "RKLB",
        "profile": {"name": "Rocket Lab", "price": 54.5, "change_pct": -1.2, "asof": "2026-12-08T09:00"},
        "news": [{"title": "Neutron slips", "at": "2026-12-07T22:00:00Z", "summary": "delay"}],
        "filings": [{"date": "2026-12-01", "form": "8-K", "summary": "Item 7.01"}],
        "events": [{"date": "2027-02-20", "title": "RKLB earnings"}],
        "journal": {"created": "2026-11-30T10:00:00", "conviction": 4, "thesis": "Neutron on time"},
        "ideas": [],
        "move": None,
        "breaking": [],
    }
    kinds = [m["kind"] for m in research.markers(ctx)]
    assert set(kinds) == {"N", "F", "E", "J"}
    p = research.prompt(ctx)
    assert "Neutron slips" in p and "My thesis" in p and "not advice" in p
