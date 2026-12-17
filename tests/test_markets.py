"""Ticker lists, the Robinhood holdings file and the Notion task sync."""

import json
import sys
from pathlib import Path

import pytest

from agent import markets, sources

# Ticker lists

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture(autouse=True)
def tmp_file(tmp_path, monkeypatch):
    monkeypatch.setattr(markets, "LISTS_FILE", tmp_path / "market_lists.json")
    monkeypatch.setattr(markets, "load", lambda: {"market": {"indices": ["^GSPC"], "watchlist": ["NVDA"]}})


def test_first_run_seeds_from_config():
    lists = markets.get()
    assert lists == [{"name": "Indices & macro", "symbols": ["^GSPC"]}, {"name": "Watchlist", "symbols": ["NVDA"]}]
    assert markets.LISTS_FILE.exists()


def test_save_cleans_and_dedupes():
    out = markets.save([{"name": " Tech ", "symbols": ["nvda", "NVDA", " brk-b ", "BTC-USD", "^vix"]}])
    assert out == [{"name": "Tech", "symbols": ["NVDA", "BRK-B", "BTC-USD", "^VIX"]}]
    assert markets.get() == out


@pytest.mark.parametrize(
    "bad",
    [
        [],
        [{"name": "", "symbols": []}],
        [{"name": "A", "symbols": []}, {"name": "a", "symbols": []}],
        [{"name": "A", "symbols": ["NOT A TICKER"]}],
        [{"name": "A", "symbols": ["../etc"]}],
    ],
)
def test_rejects_bad_lists(bad):
    with pytest.raises(ValueError):
        markets.save(bad)


def test_build_first_list_is_market_rest_is_watchlist():
    lists = [
        {"name": "Idx", "symbols": ["^GSPC", "NVDA"]},
        {"name": "Tech", "symbols": ["NVDA", "AMD", "ZZZZ"]},
        {"name": "More", "symbols": ["AMD", "INTC"]},
    ]
    q = lambda s: {"symbol": s, "name": s, "price": 1, "change_pct": 0}
    snap = markets.build_lists(lists, [q("^GSPC"), q("NVDA"), q("AMD"), q("INTC")])
    assert [x["symbol"] for x in snap["market"]] == ["^GSPC", "NVDA"]
    # no duplicates, and nothing already in the overview list
    assert [x["symbol"] for x in snap["watchlist"]] == ["AMD", "INTC"]
    assert snap["market_lists"][1]["missing"] == ["ZZZZ"]


# Holdings and Notion


@pytest.fixture
def hfile(tmp_path, monkeypatch):
    f = tmp_path / "holdings.json"
    monkeypatch.setattr(markets, "HOLDINGS_FILE", f)
    markets._cache.update(at=0, key=None, quotes={})
    return f


def fake_fetch(symbols):
    px = {"AAA": (110.0, 10.0), "BBB": (50.0, -50.0)}
    return [
        {"symbol": s, "name": s, "price": px[s][0], "change_pct": px[s][1], "asof": "2026-12-02"}
        for s in symbols
        if s in px
    ]


def test_holdings_math(hfile):
    hfile.write_text(
        json.dumps(
            {
                "cash": 5,
                "positions": [
                    {"symbol": "AAA", "shares": 2, "avg_cost": 100},
                    {"symbol": "BBB", "shares": 1, "avg_cost": None},
                    {"symbol": "ZZZ", "shares": 3, "avg_cost": 1},
                ],
            }
        )
    )
    b = markets.build_holdings(fake_fetch)
    rows = {r["symbol"]: r for r in b["positions"]}
    assert rows["AAA"]["value"] == 220 and rows["AAA"]["total_pl"] == 20 and rows["AAA"]["total_pct"] == 10
    assert rows["AAA"]["day_pl"] == 20  # 220 now, 200 yesterday
    assert rows["BBB"]["total_pl"] is None and rows["BBB"]["day_pl"] == -50
    assert rows["ZZZ"]["price"] is None  # no quote: listed, not counted
    t = b["totals"]
    assert t["value"] == 275 and t["invested"] == 270 and t["day_pl"] == -30 and t["total_pl"] == 20
    assert b["positions"][0]["symbol"] == "AAA"  # biggest first


def test_holdings_validate_and_save(hfile):
    d = markets.save_positions(
        [
            {"symbol": "aapl", "shares": "2", "avg_cost": ""},
            {"symbol": "AAPL", "shares": 1},
            {"symbol": "X", "shares": 0},
            {"symbol": "", "shares": 1},
            "junk",
        ]
    )
    assert d["positions"] == [{"symbol": "AAPL", "shares": 2.0, "avg_cost": None}]


def test_holdings_empty(hfile):
    assert markets.build_holdings(fake_fetch)["positions"] == []


CFG = {
    "notion": {
        "token": "t",
        "database_id": "db",
        "title_prop": "Task Name",
        "date_prop": "Due Date",
        "status_prop": "Status",
        "priority_prop": "Priority",
        "type_prop": "Task Type",
        "new_status": "Not started",
        "done_values": ["Complete", "Done"],
    }
}
META = {
    "title": "Task Name",
    "status_kind": "status",
    "statuses": ["Not started", "Done"],
    "priorities": ["High", "Low"],
    "types": ["OSU"],
    "has_date": True,
}


class Resp:
    status_code = 200

    def __init__(self, j):
        self._j = j

    def json(self):
        return self._j


def test_notion_create_builds_properties(monkeypatch):
    monkeypatch.setattr(sources, "meta", lambda cfg: META)
    sent = {}
    monkeypatch.setattr(
        sources.requests,
        "post",
        lambda url, headers, json, timeout: sent.update(url=url, body=json) or Resp({"id": "p1", "url": "u"}),
    )
    out = sources.create(CFG, "  Study  ", "2026-12-04T15:00", "High", "Nope")
    p = sent["body"]["properties"]
    assert out == {"id": "p1", "url": "u"} and sent["url"].endswith("/pages")
    assert p["Task Name"]["title"][0]["text"]["content"] == "Study"
    assert (
        p["Due Date"]["date"]["start"].startswith("2026-12-04T15:00") and len(p["Due Date"]["date"]["start"]) > 16
    )  # has offset
    assert p["Priority"] == {"select": {"name": "High"}} and "Task Type" not in p  # unknown option dropped
    assert p["Status"] == {"status": {"name": "Not started"}}


def test_notion_done_status_and_set(monkeypatch):
    monkeypatch.setattr(sources, "meta", lambda cfg: META)
    assert sources.done_status(CFG) == "Done"  # "Complete" isn't a real option here
    sent = {}
    monkeypatch.setattr(
        sources.requests, "patch", lambda url, headers, json, timeout: sent.update(url=url, body=json) or Resp({})
    )
    sources.set_status(CFG, "abc", "Done")
    assert sent["body"] == {"properties": {"Status": {"status": {"name": "Done"}}}}
    with pytest.raises(RuntimeError):
        sources.set_status(CFG, "abc", "Bogus")


def test_notion_date_only():
    assert sources._date("2026-12-04") == {"start": "2026-12-04"}
    assert sources._date(None) is None


def test_notion_update_only_sends_changes(monkeypatch):
    monkeypatch.setattr(sources, "meta", lambda cfg: META)
    sent = {}
    monkeypatch.setattr(
        sources.requests, "patch", lambda url, headers, json, timeout: sent.update(url=url, body=json) or Resp({})
    )
    sources.update(CFG, "pg", due="2026-12-09")
    assert sent["body"] == {"properties": {"Due Date": {"date": {"start": "2026-12-09"}}}}
    sources.update(CFG, "pg", title="New", priority=None, task_type="OSU", status="Done")
    p = sent["body"]["properties"]
    assert p["Task Name"]["title"][0]["text"]["content"] == "New" and p["Priority"] == {"select": None}
    assert (
        p["Task Type"] == {"select": {"name": "OSU"}}
        and p["Status"] == {"status": {"name": "Done"}}
        and "Due Date" not in p
    )
    sources.update(CFG, "pg", due=None)
    assert sent["body"]["properties"]["Due Date"] == {"date": None}
    with pytest.raises(RuntimeError):
        sources.update(CFG, "pg", priority="Urgent")
    with pytest.raises(RuntimeError):
        sources.update(CFG, "pg", title="  ")
    assert sources.update(CFG, "pg") is False


# CSV import
RH = """"Activity Date","Process Date","Settle Date","Instrument","Description","Trans Code","Quantity","Price","Amount"
"3/10/2026","3/10/2026","3/11/2026","NVDA","NVIDIA","Sell","5","$150.00","$750.00"
"1/05/2026","1/05/2026","1/06/2026","NVDA","NVIDIA","Buy","10","$100.00","($1,000.00)"
"2/01/2026","2/01/2026","2/02/2026","NVDA","NVIDIA","Buy","10","$120.00","($1,200.00)"
"2/15/2026","2/15/2026","2/16/2026","SOFI","SoFi","Buy","3","$10.00","($30.00)"
"2/20/2026","2/20/2026","2/21/2026","SOFI","SoFi","Sell","3","$12.00","$36.00"
"2/25/2026","2/25/2026","2/26/2026","","ACH Deposit","ACH","","","$500.00"
"","","","","","","","","The data provided is for informational purposes only."
"""


def test_robinhood_activity_report_becomes_positions():
    pos, kind = markets.parse_csv(RH)
    assert kind == "Robinhood activity report"
    assert pos == [{"symbol": "NVDA", "shares": 15.0, "avg_cost": 110.0}]  # SOFI was sold out


def test_positions_csv_with_total_cost_basis():
    pos, _ = markets.parse_csv(
        'Symbol,Description,Quantity,Cost Basis Total\nAAPL,Apple,4,"$800.00"\nVTI,Vanguard,2.5,\n'
    )
    assert pos == [
        {"symbol": "AAPL", "shares": 4.0, "avg_cost": 200.0},
        {"symbol": "VTI", "shares": 2.5, "avg_cost": None},
    ]


def test_import_previews_then_saves(tmp_path, monkeypatch):
    monkeypatch.setattr(markets, "HOLDINGS_FILE", tmp_path / "h.json")
    (tmp_path / "h.json").write_text('{"cash": 12.5, "account": "Individual"}')
    r = markets.import_csv(RH, save=False)
    assert r["positions"][0]["symbol"] == "NVDA" and markets.load_holdings().get("positions") is None
    markets.import_csv(RH, save=True)
    d = markets.load_holdings()
    assert d["cash"] == 12.5 and d["source"] == "Robinhood (CSV)" and d["positions"][0]["shares"] == 15.0


def test_import_rejects_unknown_files():
    with pytest.raises(ValueError, match="Symbol"):
        markets.parse_csv("a,b\n1,2\n")
