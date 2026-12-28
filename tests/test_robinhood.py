"""The Robinhood connection: sign-in checks, read-only limit and syncing (a fake Robinhood, no network)."""

import json
import time
from urllib.parse import parse_qs, urlparse

import pytest

from agent import markets, robinhood

DATA = {
    "get_accounts": {
        "accounts": [
            {"account_number": "222", "is_default": False, "brokerage_account_type": "individual"},
            {"account_number": "11111234", "is_default": True, "brokerage_account_type": "individual"},
        ]
    },
    "get_portfolio": {"cash": "15.16"},
}
PAGES = {
    None: {
        "positions": [{"symbol": "BRK.B", "quantity": "2.5", "average_buy_price": "400.1", "type": "long"}],
        "next": "p2",
    },
    "p2": {
        "positions": [
            {"symbol": "NVDA", "quantity": "6.0", "type": "long"},
            {"symbol": "TSLA", "quantity": "3", "average_buy_price": "9", "type": "short"},
        ]
    },
}


class Reply:
    def __init__(self, body=None, code=200, headers=None, raw=None):
        self.status_code, self.body, self.headers = code, body, headers or {"content-type": "application/json"}
        self.content = raw or b""

    def json(self):
        return self.body


class Fake:
    """Stands in for requests.post and remembers what it was asked."""

    def __init__(self):
        self.tools, self.urls, self.token_codes, self.reject, self.sse = [], [], [], set(), False
        self.data = json.loads(json.dumps(DATA))

    def __call__(self, url, json=None, data=None, headers=None, **kw):
        assert kw["allow_redirects"] is False
        self.urls.append(url)
        if url == robinhood.REGISTER:
            return Reply({"client_id": "cid"}, 201)
        if url == robinhood.TOKENS:
            self.last_token = data
            code = self.token_codes.pop(0) if self.token_codes else 200
            return Reply({"access_token": "new", "refresh_token": "r2", "expires_in": 3600}, code)
        assert url == robinhood.MCP
        if headers["Authorization"].removeprefix("Bearer ") in self.reject:
            return Reply(code=401)
        if "id" not in json:
            return Reply(code=202)
        if json["method"] == "initialize":
            return Reply(
                {"id": json["id"], "result": {"protocolVersion": "2025-06-18"}},
                headers={"content-type": "application/json", "mcp-session-id": "s"},
            )
        assert headers["Mcp-Session-Id"] == "s"
        name, args = json["params"]["name"], json["params"]["arguments"]
        self.tools.append((name, args))
        out = PAGES[args.get("cursor")] if name == "get_equity_positions" else self.data[name]
        return self.wrap({"id": json["id"], "result": {"content": [{"type": "text", "text": dumps({"data": out})}]}})

    def wrap(self, msg):
        if not self.sse:
            return Reply(msg)
        return Reply(
            headers={"content-type": "text/event-stream"}, raw=f"event: message\r\ndata: {dumps(msg)}\r\n\r\n".encode()
        )


dumps = json.dumps


@pytest.fixture
def rh(tmp_path, monkeypatch):
    fake = Fake()
    monkeypatch.setattr(robinhood, "TOKEN_FILE", tmp_path / "robinhood_token.json")
    monkeypatch.setattr(markets, "HOLDINGS_FILE", tmp_path / "holdings.json")
    monkeypatch.setattr(robinhood, "STATUS", {"error": None, "expired": False})
    monkeypatch.setattr(robinhood, "_pending", {})
    monkeypatch.setattr(robinhood, "load", lambda: {"server": {"port": 8787}})
    monkeypatch.setattr(robinhood.requests, "post", fake)
    return fake


def token(expires=3600, access="old"):
    robinhood._write(
        {"client_id": "cid", "access_token": access, "refresh_token": "r1", "expires_at": time.time() + expires}
    )


@pytest.mark.parametrize("sse", [False, True])
def test_sync_reads_the_main_account(rh, sse):
    rh.sse = sse
    token()
    robinhood.sync()
    h = markets.load_holdings()
    assert h["account"] == "Individual ••1234" and h["cash"] == 15.16 and h["source"] == "Robinhood"
    assert h["positions"] == [
        {"symbol": "BRK-B", "shares": 2.5, "avg_cost": 400.1},
        {"symbol": "NVDA", "shares": 6.0, "avg_cost": None},
    ]
    assert {a["account_number"] for t, a in rh.tools if t != "get_accounts"} == {"11111234"}


def test_only_reading_tools_are_allowed(rh):
    token()
    s = robinhood._Session()
    for tool in ("place_equity_order", "cancel_equity_order", "create_watchlist", "get_bank_accounts"):
        with pytest.raises(PermissionError):
            s.call(tool)
    assert rh.tools == [] and all(t.startswith("get_") for t in robinhood.READ_TOOLS)


def test_a_bad_answer_keeps_the_old_positions(rh):
    token()
    markets.write_holdings({"positions": [{"symbol": "SPY", "shares": 1, "avg_cost": 1}]})
    rh.data["get_portfolio"] = {}
    with pytest.raises(RuntimeError, match="expected format"):
        robinhood.sync()
    assert markets.load_holdings()["positions"][0]["symbol"] == "SPY"


def test_token_is_refreshed_when_old_or_refused(rh):
    token(expires=-5)
    robinhood.sync()
    assert robinhood._read()["refresh_token"] == "r2" and rh.last_token["refresh_token"] == "r1"
    token()
    rh.reject = {"old"}
    robinhood.sync()
    assert robinhood._read()["access_token"] == "new"


def test_an_ended_sign_in_stops_the_background_sync(rh):
    token(expires=-5)
    rh.token_codes = [400]
    with pytest.raises(robinhood.SignInNeeded):
        robinhood.tick()
    n = len(rh.urls)
    robinhood.tick()
    assert robinhood.STATUS["expired"] and len(rh.urls) == n


def test_a_server_hiccup_is_not_an_ended_sign_in(rh):
    token(expires=-5)
    rh.token_codes = [503]
    with pytest.raises(RuntimeError):
        robinhood.sync()
    assert not robinhood.STATUS["expired"]


def test_sign_in_from_button_to_synced(rh, monkeypatch):
    opened = []
    monkeypatch.setattr(robinhood.webbrowser, "open", opened.append)
    assert robinhood.robinhood_connect()["waiting"]
    q = {k: v[0] for k, v in parse_qs(urlparse(opened[0]).query).items()}
    assert opened[0].startswith("https://robinhood.com/oauth?") and q["code_challenge_method"] == "S256"
    back = robinhood.robinhood_callback
    assert back("c", "wrong").status_code == 400 and not robinhood.connected()
    assert b"Synced 2 positions" in back("c", q["state"], robinhood.MCP).body
    assert back("c", q["state"], robinhood.MCP).status_code == 400  # works once
    s = robinhood.robinhood_status()
    assert s["connected"] and "new" not in str(s) and "r2" not in str(s)
    assert not robinhood.robinhood_disconnect()["connected"]
    assert len(markets.load_holdings()["positions"]) == 2


def test_other_websites_cant_change_the_connection():
    for r in robinhood.router.routes:
        if r.methods != {"GET"}:
            assert robinhood.own_page in [d.call for d in r.dependant.dependencies], r.path


def test_an_answer_from_someone_else_is_refused(rh):
    robinhood.begin()
    with pytest.raises(RuntimeError, match="didn't come from Robinhood"):
        robinhood.finish("c", robinhood._pending["state"], "https://evil.example")
    assert not robinhood.connected()
