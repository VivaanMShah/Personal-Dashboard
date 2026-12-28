"""Robinhood, connected straight from the dashboard. Reads your positions and cash; never trades.

You sign in on Robinhood's own page (Settings > Portfolio > Connect Robinhood), and the dashboard keeps only the token
it gets back, in secrets/robinhood_token.json. sync() then copies your main account into data/holdings.json.

Robinhood has no read-only sign-in: the token itself could place orders in an "Agentic" account. So the limit is here:
_Session.call() refuses every tool that isn't in READ_TOOLS. Don't add a tool that changes anything, and don't hand this
module to a bot or a model.
"""

import base64
import hashlib
import html
import json
import os
import secrets
import threading
import time
import webbrowser
from datetime import datetime
from urllib.parse import urlencode

import requests
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse

from . import markets
from .config import SECRETS, load, own_page

# From https://agent.robinhood.com/.well-known/oauth-authorization-server. Fixed here, so nothing can point the token elsewhere.
MCP = "https://agent.robinhood.com/mcp/trading"
REGISTER = "https://agent.robinhood.com/oauth/trading/register"
AUTHORIZE = "https://robinhood.com/oauth"
TOKENS = "https://api.robinhood.com/oauth2/token/"
SCOPE = "internal"

READ_TOOLS = frozenset({"get_accounts", "get_equity_positions", "get_portfolio"})
TOKEN_FILE = SECRETS / "robinhood_token.json"
SIGN_IN_SECONDS = 600

STATUS = {"error": None, "expired": False}
_pending: dict = {}  # the sign-in in progress: state, verifier, client_id, redirect, at
_lock = threading.RLock()  # one sync or token change at a time, since a refresh token may only work once


class SignInNeeded(RuntimeError):
    """The saved sign-in is missing or no longer accepted."""


# --- Token ---
def _read() -> dict:
    try:
        d = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(d: dict) -> None:
    TOKEN_FILE.parent.mkdir(exist_ok=True)
    tmp = TOKEN_FILE.with_name("robinhood_token.tmp.json")
    tmp.write_text(json.dumps(d), encoding="utf-8")
    os.replace(tmp, TOKEN_FILE)


def connected() -> bool:
    return bool(_read().get("access_token"))


def _keep(reply: dict, client_id: str, old_refresh: str = "") -> None:
    if not reply.get("access_token"):
        raise RuntimeError("Robinhood didn't return a token")
    _write(
        {
            "client_id": client_id,
            "access_token": reply["access_token"],
            "refresh_token": reply.get("refresh_token") or old_refresh,
            "expires_at": time.time() + float(reply.get("expires_in") or 3600),
        }
    )


def _token(force=False) -> str:
    """A working access token, refreshed when it's about to run out (or when `force`)."""
    with _lock:
        d = _read()
        if not d.get("access_token"):
            raise SignInNeeded("Robinhood isn't connected")
        if not force and time.time() < d.get("expires_at", 0) - 60:
            return d["access_token"]
        if not d.get("refresh_token"):
            raise SignInNeeded("The Robinhood sign-in ran out")
        r = requests.post(
            TOKENS,
            data={
                "grant_type": "refresh_token",
                "refresh_token": d["refresh_token"],
                "client_id": d["client_id"],
                "resource": MCP,
            },
            timeout=20,
            allow_redirects=False,
        )
        if r.status_code in (400, 401, 403):
            raise SignInNeeded("The Robinhood sign-in ran out")
        if r.status_code != 200:
            raise RuntimeError(f"Robinhood's sign-in server answered {r.status_code}")
        _keep(r.json(), d["client_id"], d["refresh_token"])
        return _read()["access_token"]


# --- Reading (MCP over HTTP) ---
def _reply(r, rid: int) -> dict:
    """The JSON-RPC answer in a response, which is either plain JSON or a short event stream."""
    if "text/event-stream" not in r.headers.get("content-type", ""):
        return r.json()
    for block in r.content.decode("utf-8").replace("\r\n", "\n").split("\n\n"):
        data = "\n".join(ln[5:].removeprefix(" ") for ln in block.split("\n") if ln.startswith("data:"))
        if data:
            msg = json.loads(data)
            if msg.get("id") == rid:
                return msg
    raise RuntimeError("Robinhood sent an empty answer")


class _Session:
    """One short conversation with Robinhood's server."""

    def __init__(self):
        self.id, self.n, self.version = None, 0, "2025-06-18"
        hello = self._send(
            "initialize",
            {
                "protocolVersion": self.version,
                "capabilities": {},
                "clientInfo": {"name": "personal-dashboard", "version": "1"},
            },
        )
        self.version = hello.get("protocolVersion") or self.version
        self._send("notifications/initialized", None, notify=True)

    def _send(self, method: str, params: dict | None, notify=False) -> dict:
        self.n += 1
        body = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            body["params"] = params
        if not notify:
            body["id"] = self.n
        for again in (False, True):
            head = {
                "Authorization": f"Bearer {_token(force=again)}",
                "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": self.version,
            }
            if self.id:
                head["Mcp-Session-Id"] = self.id
            r = requests.post(MCP, json=body, headers=head, timeout=30, allow_redirects=False)
            if r.status_code != 401:
                break
        if r.status_code == 401:
            raise SignInNeeded("Robinhood refused the saved sign-in")
        if r.status_code not in (200, 202, 204):
            raise RuntimeError(f"Robinhood answered {r.status_code}")
        self.id = r.headers.get("mcp-session-id") or self.id
        if notify:
            return {}
        msg = _reply(r, self.n)
        if msg.get("error"):
            raise RuntimeError(f"Robinhood: {str(msg['error'].get('message'))[:150]}")
        return msg.get("result") or {}

    def call(self, tool: str, **args) -> dict:
        if tool not in READ_TOOLS:
            raise PermissionError(f"{tool} is not allowed: the dashboard only reads from Robinhood")
        res = self._send("tools/call", {"name": tool, "arguments": args})
        text = "".join(c.get("text", "") for c in res.get("content") or [] if c.get("type") == "text")
        if res.get("isError"):
            raise RuntimeError(f"Robinhood: {text[:150]}")
        out = res.get("structuredContent") or json.loads(text)
        return out["data"]


def fetch(session) -> dict:
    """{account, cash, positions} for your main account. Raises rather than guess when something is missing."""
    accounts = [a for a in session.call("get_accounts")["accounts"] if not a.get("deactivated")]
    main = next((a for a in accounts if a.get("is_default")), None)
    if not main:
        raise RuntimeError("Robinhood didn't list a main account")
    number = main["account_number"]
    rows, cursor = [], None
    for _ in range(50):
        page = session.call("get_equity_positions", account_number=number, **({"cursor": cursor} if cursor else {}))
        rows += page["positions"]
        cursor = page.get("next")
        if not cursor:
            break
    else:
        raise RuntimeError("Robinhood sent too many pages of positions")
    positions = [
        {
            "symbol": p["symbol"].replace(".", "-"),  # Yahoo writes BRK.B as BRK-B
            "shares": p["quantity"],
            "avg_cost": p.get("average_buy_price"),
        }
        for p in rows
        if p.get("type", "long") == "long"
    ]
    kind = str(main.get("brokerage_account_type") or "account").replace("_", " ").capitalize()
    cash = float(session.call("get_portfolio", account_number=number)["cash"])
    return {
        "account": f"{kind} ••{number[-4:]}",
        "cash": cash,
        "positions": markets.validate_holdings(positions),
    }


def sync() -> dict:
    """Copy your Robinhood account into data/holdings.json. If anything fails, the old file stays as it was."""
    with _lock:
        try:
            got = fetch(_Session())
            markets.write_holdings(
                {**got, "source": "Robinhood", "synced_at": datetime.now().isoformat(timespec="seconds")}
            )
            STATUS.update(error=None, expired=False)
            return got
        except SignInNeeded as e:
            STATUS.update(error=str(e), expired=True)
            raise
        except requests.RequestException:
            STATUS["error"] = "Couldn't reach Robinhood"
            raise RuntimeError(STATUS["error"]) from None
        except (KeyError, TypeError, ValueError):
            STATUS["error"] = "Robinhood's answer wasn't in the expected format"
            raise RuntimeError(STATUS["error"]) from None
        except RuntimeError as e:
            STATUS["error"] = str(e)
            raise


def tick() -> None:
    """Background loop: sync while connected. After a sign-in runs out it waits for you to reconnect."""
    if connected() and not STATUS["expired"]:
        sync()


# --- Signing in ---
def begin() -> str:
    """Start a sign-in and return Robinhood's page for it."""
    redirect = f"http://localhost:{load()['server']['port']}/api/connect/robinhood/callback"
    r = requests.post(
        REGISTER,
        json={
            "client_name": "Personal Dashboard",
            "redirect_uris": [redirect],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
            "scope": SCOPE,
        },
        timeout=20,
        allow_redirects=False,
    )
    if r.status_code not in (200, 201):
        raise RuntimeError(f"Robinhood wouldn't register the dashboard (error {r.status_code})")
    client_id = r.json()["client_id"]
    verifier, state = secrets.token_urlsafe(64), secrets.token_urlsafe(32)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    _pending.clear()
    _pending.update(state=state, verifier=verifier, client_id=client_id, redirect=redirect, at=time.time())
    return f"{AUTHORIZE}?" + urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
            "scope": SCOPE,
            "resource": MCP,
        }
    )


def waiting() -> bool:
    return bool(_pending) and time.time() - _pending["at"] < SIGN_IN_SECONDS


def finish(code: str, state: str, iss: str = "") -> None:
    """Swap the code Robinhood sent back for a token. Only the sign-in started here, once, counts."""
    if not waiting() or not secrets.compare_digest(state.encode(), _pending["state"].encode()):
        raise RuntimeError("This sign-in wasn't started from the dashboard, or it took too long")
    p = dict(_pending)
    _pending.clear()
    if iss and iss != MCP:
        raise RuntimeError("That answer didn't come from Robinhood")
    if not code:
        raise RuntimeError("Robinhood sign-in was cancelled")
    r = requests.post(
        TOKENS,
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": p["redirect"],
            "client_id": p["client_id"],
            "code_verifier": p["verifier"],
            "resource": MCP,
        },
        timeout=20,
        allow_redirects=False,
    )
    if r.status_code != 200:
        raise RuntimeError(f"Robinhood didn't accept the sign-in (error {r.status_code})")
    with _lock:
        _keep(r.json(), p["client_id"])
        STATUS.update(error=None, expired=False)


# --- Routes ---
router = APIRouter()


def status() -> dict:
    h = markets.load_holdings()
    return {
        "connected": connected(),
        "waiting": waiting(),
        **STATUS,
        "synced_at": h.get("synced_at") if h.get("source") == "Robinhood" else None,
        "account": h.get("account"),
        "positions": len(h.get("positions") or []),
    }


@router.get("/api/connect/robinhood")
def robinhood_status():
    return status()


@router.post("/api/connect/robinhood", dependencies=[Depends(own_page)])
def robinhood_connect():
    """Opens Robinhood's sign-in in the browser on this PC (it has to come back to localhost)."""
    try:
        url = begin()
    except (requests.RequestException, KeyError, ValueError):
        raise HTTPException(502, "Couldn't reach Robinhood's sign-in")
    except RuntimeError as e:
        raise HTTPException(502, str(e))
    STATUS["error"] = None
    webbrowser.open(url)
    return status()


@router.get("/api/connect/robinhood/callback", include_in_schema=False)
def robinhood_callback(code: str = "", state: str = "", iss: str = ""):
    try:
        finish(code, state, iss)
    except (RuntimeError, ValueError, requests.RequestException) as e:
        msg = str(e) if type(e) is RuntimeError else "Couldn't finish the Robinhood sign-in. Try again."
        STATUS["error"] = msg
        return _page("Not connected", msg, 400)
    try:
        n = len(sync()["positions"])
    except RuntimeError as e:
        return _page("Connected", f"The first sync didn't work yet: {e}. It will try again on its own.")
    return _page("Robinhood is connected", f"Synced {n} positions. You can close this tab.")


@router.post("/api/connect/robinhood/sync", dependencies=[Depends(own_page)])
def robinhood_sync():
    try:
        sync()
    except RuntimeError as e:
        raise HTTPException(502, str(e))
    return status()


@router.delete("/api/connect/robinhood", dependencies=[Depends(own_page)])
def robinhood_disconnect():
    """Forget the token. Your last synced positions stay."""
    with _lock:
        TOKEN_FILE.unlink(missing_ok=True)
        _pending.clear()
        STATUS.update(error=None, expired=False)
    return status()


def _page(title: str, text: str, code: int = 200) -> HTMLResponse:
    return HTMLResponse(
        "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
        f"<title>{html.escape(title)}</title><body style='font:16px system-ui;max-width:32rem;margin:20vh auto;padding:0 1rem'>"
        f"<h1>{html.escape(title)}</h1><p>{html.escape(text)}</p>",
        code,
        headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"},
    )
