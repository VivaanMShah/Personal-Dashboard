"""Research desk: ticker tagging, paper trade ideas, your alerts, risk, screens, Fed calendar, SEC filings,
alert dedupe and the Hermes job scheduler. No network; data files go to a temp folder; nothing is really sent."""

from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

from agent import alerts
from agent.hermes import jobs
from agent.invest import ideas, market


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(market, "DATA", tmp_path)
    monkeypatch.setattr(alerts, "STATE", tmp_path / "alerts.json")
    monkeypatch.setattr(jobs, "DIR", tmp_path / "notes")
    sent = []
    monkeypatch.setattr(
        alerts,
        "send",
        lambda alert, cfg, now, sender=None: (
            sent.append(alert)
            or {
                "kind": alert["kind"],
                "key": alert["key"],
                "title": alert["title"],
                "message": alert["message"],
                "at": now.isoformat(),
            }
        ),
    )
    return sent


CFG = {"alerts": {"quiet_hours": "23:30-07:30"}}
NOON = datetime(2026, 12, 7, 12, 0)


# ---- tickers ----
def test_tag_by_symbol_and_name():
    names = {"NVDA": ["nvidia"], "SOFI": ["sofi"], "AMD": [], "INTR": ["inter&co"]}.get
    uni = ["NVDA", "SOFI", "AMD", "INTR"]
    assert market.tag("Nvidia beats estimates as SoFi slides", uni, names) == ["NVDA", "SOFI"]
    assert market.tag("$AMD jumps; Inter&Co files", uni, names) == ["AMD", "INTR"]
    assert market.tag("Ahmad's AMDOCS deal, internal memo", uni, names) == []  # no partial words


def test_stocks_keeps_plain_tickers():
    assert market.stocks(["NVDA", "^GSPC", "BTC-USD", "ES=F", "NVDA", "BRK.B"]) == ["NVDA", "BRK.B"]


# ---- trade ideas ----
def test_idea_entry_stop_target_and_scorecard(isolated):
    a = ideas.add(
        {"symbol": "NVDA", "thesis": "AI capex", "entry": 100, "entry_rule": "below", "stop": 90, "target": 120},
        price=105,
    )
    assert a["status"] == "watching" and a["return_pct"] is None
    b = ideas.add({"symbol": "SOFI", "direction": "short", "thesis": "rich valuation", "stop": 30}, price=25)
    assert b["status"] == "open"
    rows = ideas._load()["ideas"]
    assert ideas.step(rows[0], 99, NOON) == ["entry triggered at $99"]
    assert rows[0]["status"] == "open" and rows[0]["open_price"] == 99
    out = ideas.step(rows[0], 121, NOON)
    assert rows[0]["status"] == "target" and "target reached" in out[0]
    assert ideas.paper_return(rows[0]) == pytest.approx(22.22, abs=0.01)
    ideas.step(rows[1], 31, NOON)  # short stopped out above
    assert rows[1]["status"] == "stopped" and ideas.paper_return(rows[1]) == -24.0
    sc = ideas.scorecard([ideas.with_return(r) for r in rows])
    assert (
        sc["closed"] == 2
        and sc["wins"] == 1
        and sc["win_rate"] == 50
        and sc["avg_return"] == pytest.approx(-0.89, abs=0.01)
    )


def test_idea_validation():
    with pytest.raises(ValueError):
        ideas.validate({"symbol": "NVDA", "thesis": "x", "stop": 130, "target": 120})  # long with stop above target
    with pytest.raises(ValueError):
        ideas.validate({"symbol": "NVDA", "thesis": "x", "entry": 100})  # entry without a rule
    with pytest.raises(ValueError):
        ideas.validate({"symbol": "NVDA", "thesis": ""})


def test_idea_check_alerts_once(isolated):
    ideas.add({"symbol": "NVDA", "thesis": "t", "target": 110}, price=100)
    q = lambda syms: {"NVDA": {"price": 111, "change_pct": 2}}
    got = ideas.check(NOON, q, CFG)
    assert len(got) == 1 and isolated[-1]["kind"] == "ideas"
    assert ideas.check(NOON, q, CFG) == []  # closed now: nothing more


def test_idea_close_by_you():
    i = ideas.add({"symbol": "NVDA", "thesis": "t"}, price=100)
    ideas.step(ideas._load()["ideas"][0], 100, NOON)
    out = ideas.update(i["id"], {"status": "closed"})
    assert out["status"] == "closed" and out["return_pct"] == 0.0


# ---- your alerts ----
def test_custom_hits():
    items = [
        {"id": 1, "kind": "price", "symbol": "NVDA", "op": "below", "value": 150},
        {"id": 2, "kind": "move", "symbol": "SOFI", "pct": 5, "op": "down"},
        {"id": 3, "kind": "move", "symbol": "NVDA", "pct": 5, "op": "up"},
        {"id": 4, "kind": "reminder", "title": "Call", "at": "2026-12-07T11:00"},
        {"id": 5, "kind": "reminder", "title": "Later", "at": "2026-12-07T13:00"},
        {"id": 6, "kind": "price", "symbol": "NVDA", "op": "above", "value": 1, "fired": "x"},
    ]
    q = {
        "NVDA": {"price": 149, "change_pct": -6, "asof": "Dec 7"},
        "SOFI": {"price": 20, "change_pct": -5.5, "asof": "Dec 7"},
    }
    assert [i["id"] for i, _ in alerts.hits(items, q, NOON)] == [1, 2, 4]


def test_custom_check_fires_once(isolated):
    alerts.add_move("NVDA", 5, "down", "check the news")
    alerts.add_reminder("Pay rent", "2026-12-07T09:00")
    q = lambda syms: {"NVDA": {"price": 100, "change_pct": -7, "asof": "Dec 7"}}
    assert len(alerts.check(NOON, q, CFG)) == 2
    assert {a["kind"] for a in isolated} == {"custom"}
    assert alerts.check(NOON, q, CFG) == []
    assert all(a["fired"] for a in alerts.all_alerts())


def test_custom_validation():
    with pytest.raises(ValueError):
        alerts.add_price("NVDA", "sideways", 10)
    with pytest.raises(ValueError):
        alerts.add_move("NVDA", 80)
    with pytest.raises(ValueError):
        alerts.add_reminder("x", "someday")


# ---- push ----
def test_push_dedupes_and_holds_in_quiet_hours(isolated):
    a = {"kind": "custom", "key": "k1", "title": "t", "message": "m"}
    assert alerts.push(a, CFG, datetime(2026, 12, 7, 23, 45)) is None  # quiet: held, not marked sent
    assert alerts.push(a, CFG, NOON)["key"] == "k1"
    assert alerts.push(a, CFG, NOON) is None
    assert alerts.push({**a, "key": "k2"}, CFG, datetime(2026, 12, 7, 23, 45), quiet_ok=True)
    assert len(isolated) == 2


def test_push_respects_mute(isolated):
    st = alerts.load_state()
    st["muted"]["risk"] = True
    alerts.save_state(st, NOON)
    assert alerts.push({"kind": "risk", "key": "r", "title": "t", "message": "m"}, CFG, NOON) is None
    assert isolated == []


# ---- risk ----
def test_risk_analyse():
    pos = [
        {"symbol": "NVDA", "shares": 10, "value": 3000, "weight": 30},
        {"symbol": "AMD", "shares": 10, "value": 2500, "weight": 25},
        {"symbol": "SPY", "shares": 5, "value": 3500, "weight": 35},
        {"symbol": "SOFI", "shares": 50, "value": 1000, "weight": 10},
    ]
    sector = {"NVDA": "Technology", "AMD": "Technology", "SPY": "ETFs", "SOFI": "Financial Services"}.get
    rng = np.random.default_rng(1)
    base = rng.normal(0, 0.02, 120).cumsum()
    idx = pd.date_range("2026-06-01", periods=120, freq="B")
    closes = pd.DataFrame(
        {
            "NVDA": 100 * np.exp(base),
            "AMD": 50 * np.exp(base + rng.normal(0, 0.002, 120)),
            "SPY": 500 * np.exp(rng.normal(0, 0.01, 120).cumsum()),
            "SOFI": 20 * np.exp(rng.normal(0, 0.03, 120).cumsum()),
        },
        index=idx,
    )
    closes.iloc[-10:] *= 0.7  # a late slide -> drawdown
    d = ideas.analyse(pos, {"day_pct": -3.5}, closes, sector)
    keys = {f["key"] for f in d["findings"]}
    assert "pos|NVDA" in keys and "sec|Technology" in keys and "dd" in keys and "day" in keys
    assert "pos|SPY" not in keys  # funds aren't concentration
    assert any(k.startswith("corr|") for k in keys) and d["corr"]["pairs"][0]["a"] in ("NVDA", "AMD")
    assert d["drawdown"]["current"] <= -15


# ---- screens ----
def bars(n=260, last=None):
    idx = pd.date_range("2025-11-01", periods=n, freq="B")
    c = np.linspace(100, 110, n) + np.sin(np.arange(n)) * 2
    df = pd.DataFrame({"Open": c, "High": c + 1, "Low": c - 1, "Close": c, "Volume": np.full(n, 1e6)}, index=idx)
    if last:
        for k, v in last.items():
            df.iloc[-1, df.columns.get_loc(k)] = v
    return df


def test_screen_signals():
    df = bars(last={"Open": 125, "High": 131, "Close": 130, "Volume": 3.5e6})
    kinds = {s["kind"]: s for s in market.signals("NVDA", df, held=True)}
    assert kinds["volume"]["strong"] and kinds["high"]["strong"] and kinds["gap_up"]["strong"]
    assert all(s["held"] for s in kinds.values())
    assert market.signals("X", bars(n=10)) == []


# ---- events ----
FOMC = """<h4><a id="1">2026 FOMC Meetings</a></h4>
<div class="fomc-meeting"><div class="fomc-meeting__month"><strong>December</strong></div><div class="fomc-meeting__date">8-9*</div></div>
<h4><a id="2">2027 FOMC Meetings</a></h4>
<div class="fomc-meeting"><div class="fomc-meeting__month"><strong>January</strong></div><div class="fomc-meeting__date">26-27</div></div>"""


def test_parse_fomc():
    got = market.parse_fomc(FOMC)
    assert [(e["date"], e["title"]) for e in got] == [
        ("2026-12-09", "FOMC rate decision (with projections)"),
        ("2027-01-27", "FOMC rate decision"),
    ]


def test_upcoming_merges_macro():
    market.write(
        market.EVENTS,
        {
            "items": [
                {"date": "2026-12-09", "title": "FOMC rate decision", "kind": "macro"},
                {"date": "2027-03-01", "title": "far", "kind": "macro"},
            ]
        },
    )
    cfg = {"invest": {"macro": [{"date": "2026-12-10", "title": "CPI"}]}}
    got = market.upcoming(30, date(2026, 12, 6), cfg)
    assert [e["title"] for e in got] == ["FOMC rate decision", "CPI"]


# ---- filings ----
def test_filings_recent():
    sub = {
        "filings": {
            "recent": {
                "form": ["8-K", "4", "424B2", "10-Q"],
                "filingDate": ["2026-12-01", "2026-11-30", "2026-11-29", "2026-10-01"],
                "accessionNumber": ["0001-26-1", "0001-26-2", "0001-26-3", "0001-26-4"],
                "primaryDocument": ["a.htm", "xslF345X05/f4.xml", "b.htm", "q.htm"],
                "items": ["2.02,9.01", "", "", ""],
            }
        }
    }
    got = market.recent(sub, "NVDA", 1045810, date(2026, 11, 1))
    assert [f["form"] for f in got] == ["8-K", "4"]
    assert got[0]["url"] == "https://www.sec.gov/Archives/edgar/data/1045810/0001261/a.htm"
    assert "9.01" not in got[0]["summary"] and got[0]["summary"]


def test_parse_form4():
    xml = """<ownershipDocument><reportingOwner><reportingOwnerId><rptOwnerName>Jane Doe</rptOwnerName></reportingOwnerId>
    <reportingOwnerRelationship><isOfficer>1</isOfficer><officerTitle>CFO</officerTitle></reportingOwnerRelationship></reportingOwner>
    <nonDerivativeTable><nonDerivativeTransaction><transactionCoding><transactionCode>S</transactionCode></transactionCoding>
    <transactionAmounts><transactionShares><value>10000</value></transactionShares><transactionPricePerShare><value>150</value></transactionPricePerShare>
    </transactionAmounts></nonDerivativeTransaction></nonDerivativeTable></ownershipDocument>"""
    text = market.parse_form4(xml)
    assert text.startswith("Jane Doe (CFO)") and "10,000 sh" in text and "$150.00" in text and "$1.5M" in text


# ---- jobs ----
def test_schedule_runs_each_job_once(monkeypatch):
    monkeypatch.setattr(jobs, "_pick_symbol", lambda today: "NVDA")
    monkeypatch.setattr(
        market,
        "upcoming",
        lambda days, today=None, cfg=None: [
            {"date": "2026-12-07", "kind": "earnings", "symbol": "SOFI", "held": True},
            {"date": "2026-12-05", "kind": "earnings", "symbol": "AMD", "held": True},
            {"date": "2026-12-07", "kind": "earnings", "symbol": "XYZ", "held": False},
        ],
    )
    got = []
    sub = lambda kind, symbol="": got.append((kind, symbol))
    cfg = {"invest": {"research_at": "02:30", "review_at": "sun 18:00"}}
    jobs.schedule(datetime(2026, 12, 6, 2, 35), cfg, sub, model_up=False)  # model off: wait, don't mark
    assert got == []
    jobs.schedule(datetime(2026, 12, 6, 2, 40), cfg, sub, model_up=True)  # Sunday 02:40
    assert got == [("research", "NVDA")]  # recaps wait for 7am, previews for 4pm
    jobs.schedule(datetime(2026, 12, 6, 2, 50), cfg, sub, model_up=True)
    assert len(got) == 1
    jobs.schedule(datetime(2026, 12, 6, 18, 5), cfg, sub, model_up=True)
    assert got[1:] == [("weekly", ""), ("earnings_preview", "SOFI"), ("earnings_recap", "AMD")]
    jobs.schedule(datetime(2026, 12, 6, 19, 0), cfg, sub, model_up=True)
    jobs.schedule(datetime(2026, 12, 6, 21, 0), {"invest": {"agent_jobs": False}}, sub, model_up=True)
    assert len(got) == 4


class FakeSession:
    def __init__(self, sid, reply="Done. **NVDA** looks fine (as of Dec 6, 2026).", tool=True):
        self.acp_id, self.history, self.resolved, self.closed = "acp-1", [], [], False
        self.reply, self.tool = reply, tool

    def run(self, mode, message, page_history, cwd, emit, agent_session=None):
        self.mode = mode
        if self.tool:
            emit({"type": "tool", "id": "t1", "tool": "terminal", "status": "pending"})
        self.history = [{"role": "user", "content": message}, {"role": "assistant", "content": self.reply}]

    def resolve(self, tid, decision):
        self.resolved.append((tid, decision))

    def close(self):
        self.closed = True


def test_job_run_writes_note_and_denies_tools(isolated):
    note = jobs.save(
        {
            "id": "note-1",
            "kind": "research",
            "symbol": "NVDA",
            "status": "queued",
            "created": NOON.isoformat(),
            "title": "Research: NVDA",
            "text": "",
            "notify": True,
        }
    )
    made = []
    out = jobs.run(note, lambda sid: made.append(FakeSession(sid)) or made[-1], model_up=True)
    assert out["status"] == "done" and "NVDA" in out["text"] and out["tools"] == ["terminal"]
    assert made[0].mode == "research" and made[0].closed
    import time

    for _ in range(50):
        if made[0].resolved:
            break
        time.sleep(0.02)
    assert made[0].resolved == [("t1", "deny")]
    assert jobs.get("note-1")["status"] == "done"


def test_job_run_needs_model():
    note = jobs.save(
        {
            "id": "note-2",
            "kind": "weekly",
            "status": "queued",
            "created": NOON.isoformat(),
            "title": "Weekly review",
            "text": "",
        }
    )
    assert jobs.run(note, None, model_up=False)["status"] == "error"


def test_prompts_carry_the_date():
    for kind in ("research", "earnings_preview", "weekly", "ideas", "plan"):
        assert "2026" in jobs.prompt(kind, date(2026, 12, 6), "NVDA", None)
