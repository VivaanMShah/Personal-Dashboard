"""The dashboard as an MCP server, so Hermes (Chat tab, Discord) and OpenCode can read your stuff.

Hermes starts it with `python -m agent.mcp_server` and talks JSON-RPC over stdin/stdout, one message per line.
Every tool below only reads dashboard data, except add_task, alerts and paper trade ideas, which add to it.
Nothing here trades, sends email or touches files.

To add a tool: write `def my_tool(args) -> str`, decorate it with @tool(...), and it shows up in Hermes.
`propose_dashboard_change` is only offered to the admin bot (its Hermes profile sets DASH_MCP_ROLE=admin).
"""

import json
import math
import os
import re
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime

PROTOCOL = "2025-06-18"
ADMIN_ONLY = {"propose_dashboard_change"}


@dataclass
class Tool:
    name: str
    description: str
    params: dict
    fn: Callable


TOOLS: dict[str, Tool] = {}


def tool(name, description, params=None):
    """Register a function as a tool Hermes can call."""

    def wrap(fn):
        TOOLS[name] = Tool(name, description, params or {}, fn)
        return fn

    return wrap


def arg(desc, optional=False, type_="string"):
    """One parameter in a tool's schema."""
    return {"type": type_, "description": desc, **({"optional": True} if optional else {})}


def _snap():
    """The same data the page shows."""
    from .refresh import live_snapshot

    return live_snapshot()


def _date():
    return f"{date.today():%b %d, %Y}"


# Tasks, calendar, email, brief, market, news, portfolio


@tool("get_time", "Current local date and time.")
def get_time(args):
    return datetime.now().strftime("%A %Y-%m-%d %H:%M")


@tool(
    "get_tasks",
    "List open tasks (yours, Carmen, Notion, calendar). Optional keyword filter.",
    {"query": arg("keyword to filter by", optional=True)},
)
def get_tasks(args):
    q = (args.get("query") or "").lower()
    rows = [t for t in _snap().get("tasks", []) if q in (t.get("title", "") + t.get("course", "")).lower()]
    lines = []
    for t in rows[:40]:
        tag = t["source"] + (f" #{t['id']}" if t["source"] == "mine" else "")
        lines.append(f"[{tag}] {t['title']} | due {t.get('due') or 'none'} {t.get('course') or ''}".rstrip())
    return "\n".join(lines) or "no tasks"


@tool(
    "add_task",
    "Add a task to the user's task list (their Notion task list, or the local one).",
    {"title": arg("task title"), "due": arg("due as YYYY-MM-DDTHH:MM", optional=True)},
)
def add_task(args):
    from . import assistant

    where = assistant.add_task(args["title"], args.get("due"))
    return f'added "{args["title"]}"' + (" to Notion" if where == "notion" else "")


@tool("get_brief", "Today's brief (written earlier from tasks, email and headlines).")
def get_brief(args):
    b = _snap().get("brief") or {}
    return f"(as of {b.get('at')})\n{b.get('text') or 'no brief yet'}"


@tool("get_market", "Index and watchlist prices with daily % change.")
def get_market(args):
    s = _snap()
    quotes = s.get("market", []) + s.get("watchlist", [])
    return "\n".join(f"{q['name']}: {q['price']} ({q['change_pct']:+.2f}%) as of {q.get('asof')}" for q in quotes)


@tool("get_news", "Latest headlines. kind = market or world.", {"kind": arg("market or world", optional=True)})
def get_news(args):
    key = "news_world" if args.get("kind") == "world" else "news_market"
    return "\n".join(f"- {n['title']} ({n['source']}, {n.get('published', '')})" for n in _snap().get(key, [])[:12])


@tool(
    "get_email",
    "Recent inbox email from real people (read and unread), newest first. Optional keyword filter.",
    {"query": arg("keyword: sender, subject or topic", optional=True)},
)
def get_email(args):
    q = (args.get("query") or "").lower()
    lines = []
    for m in _snap().get("email", []):
        if q not in f"{m.get('from')} {m.get('title')} {m.get('summary')}".lower():
            continue
        about = m.get("summary") or m.get("snippet") or ""
        unread = "UNREAD " if m.get("unread", True) else ""
        lines.append(
            f"- {unread}{m.get('from')}: {m.get('title')} ({m.get('date')})" + (f" — {about}" if about else "")
        )
    return "\n".join(lines[:20]) or "no matching email"


@tool("get_calendar", "Upcoming Google Calendar events.")
def get_calendar(args):
    return (
        "\n".join(f"- {e.get('title')} at {e.get('due')}" for e in _snap().get("calendar", [])) or "nothing scheduled"
    )


@tool("get_portfolio", "The user's brokerage holdings (shares, average cost, cash) with today's prices where known.")
def get_portfolio(args):
    from .config import DATA

    try:
        h = json.loads((DATA / "holdings.json").read_text(encoding="utf-8"))
    except Exception:
        return "no holdings synced"
    s = _snap()
    prices = {q["symbol"]: q for q in s.get("market", []) + s.get("watchlist", [])}
    lines = [f"(synced {h.get('synced_at')}, {h.get('account')}) cash {h.get('cash')}"]
    for p in h.get("positions", []):
        line = f"- {p['symbol']}: {p['shares']} sh @ avg {p['avg_cost']}"
        if q := prices.get(p["symbol"]):
            line += f", now {q['price']} ({q['change_pct']:+.2f}% today, as of {q.get('asof')})"
        lines.append(line)
    return "\n".join(lines)


# Search: what's on the dashboard now, and everything it has seen before

WORD = re.compile(r"[a-z0-9][a-z0-9.^$%-]*", re.I)
STOP = set(
    "a an the and or of to in on for is are was be by at it this that with from as what when who how do does did my "
    "me i you your any about can should will would there their have has had not no yes".split()
)


def _words(text):
    return [w for w in (m.group(0).lower().strip(".-") for m in WORD.finditer(text or "")) if w and w not in STOP]


def _documents(snap):
    """Everything on the dashboard right now, cut into small {kind, title, text} pieces."""
    from .config import DATA

    def load(name):
        try:
            return json.loads((DATA / name).read_text(encoding="utf-8"))
        except Exception:
            return None

    out = []

    def add(kind, title, text=""):
        if title or text:
            out.append({"kind": kind, "title": str(title or "")[:200], "text": str(text or "")[:800]})

    for t in snap.get("tasks", []):
        add(
            "task",
            t.get("title"),
            f"due {t.get('due') or 'no date'} · {t.get('course') or ''} · from {t.get('source')}",
        )
    for e in snap.get("calendar", []):
        add("calendar", e.get("title"), f"at {e.get('due')}")
    for m in snap.get("email", []):
        add(
            "email",
            f"{m.get('from')}: {m.get('title')}",
            f"{m.get('date')} · {m.get('summary') or m.get('snippet') or ''}",
        )
    for key in ("news_market", "news_world"):
        for n in snap.get(key, []):
            add("news", n.get("title"), f"{n.get('source')} · {n.get('published')} · {n.get('summary') or ''}")
    for q in snap.get("market", []) + snap.get("watchlist", []):
        add(
            "quote",
            f"{q.get('symbol')} {q.get('name') or ''}",
            f"price {q.get('price')} · {q.get('change_pct', 0):+.2f}% today · as of {q.get('asof')}",
        )
    brief = snap.get("brief") or {}
    for para in re.split(r"\n\s*\n", brief.get("text") or ""):
        add("brief", f"brief ({brief.get('at')})", para)
    h = load("holdings.json") or {}
    for p in h.get("positions", []):
        add(
            "holding",
            p.get("symbol"),
            f"{p.get('shares')} shares, avg cost {p.get('avg_cost')} · synced {h.get('synced_at')}",
        )
    for lst in (load("market_lists.json") or {}).get("lists", []):
        add("market list", lst.get("name"), ", ".join(lst.get("symbols", [])))
    ideas = load("suggestions.json") or {}
    for i in ideas.get("items", []) if isinstance(ideas, dict) else []:
        add("idea", i.get("title") or i.get("kind"), i.get("text") or i.get("body") or "")
    for a in ((load("alerts.json") or {}).get("history") or [])[-25:]:
        add("alert", a.get("title"), f"{a.get('at')} · {a.get('message')}")
    return out


def search(query, snap, k=8, kinds=None):
    """Best k matches for the query, ranked with BM25 (plain keyword scoring, no model needed)."""
    docs = [d for d in _documents(snap) if not kinds or d["kind"] in kinds]
    q = _words(query)
    if not docs or not q:
        return []
    words = [_words(f"{d['kind']} {d['title']} {d['text']}") for d in docs]
    n, avg = len(docs), sum(map(len, words)) / len(docs)
    df = Counter(w for ws in words for w in set(ws))
    scored = []
    for d, ws in zip(docs, words):
        tf, score = Counter(ws), 0.0
        for w in q:
            if tf[w]:
                idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
                score += idf * tf[w] * 2.4 / (tf[w] + 1.4 * (0.25 + 0.75 * len(ws) / avg))
        if score > 0:
            scored.append((score, d))
    scored.sort(key=lambda x: -x[0])
    return [d for _, d in scored[:k]]


@tool(
    "search_dashboard",
    "Search everything on the user's dashboard (tasks, calendar, email, news, quotes, brief, holdings, ideas, alerts, "
    "watchlists) and return the best matches. Use it for any question about their own stuff.",
    {
        "query": arg("what to look for, in plain words"),
        "kind": arg(
            "optional: task, calendar, email, news, quote, brief, holding, idea, alert, market list", optional=True
        ),
    },
)
def search_dashboard(args):
    hits = search(args["query"], _snap(), k=12, kinds={args["kind"]} if args.get("kind") else None)
    return "\n".join(f"- [{d['kind']}] {d['title']}" + (f" — {d['text']}" if d["text"] else "") for d in hits) or (
        "nothing on the dashboard matches"
    )


@tool(
    "search_history",
    "Search everything the dashboard has ever seen (old headlines, emails, alerts, briefs, agent notes, chats, decisions, "
    "focus sessions) by keywords. Use for 'what did I...', 'when was...', 'last time...' questions.",
    {
        "query": arg("keywords"),
        "kind": arg("optional: headline, email, alert, brief, note, chat, task, decision, focus", optional=True),
    },
)
def search_history(args):
    from . import history

    kinds = [args["kind"]] if args.get("kind") else None
    rows = history.search(args["query"], kinds, 15) or history.search(args["query"], kinds, 15, any_word=True)
    return (
        "\n".join(
            f"- [{r['kind']} {r['ts'][:10]}] {r['title']}" + (f" — {r['snip']}" if r.get("snip") else "") for r in rows
        )
        or "nothing in history matches"
    )


@tool(
    "get_decisions",
    "Open items in the user's decision inbox (emails to answer, overdue tasks, paper ideas to review, theses to write, "
    "dashboard changes to approve). He decides them himself on the dashboard or via the links.",
)
def get_decisions(args):
    from . import decisions

    return (
        "\n".join(
            f"- {d['title']}: {d['why'][:200]} (options: {', '.join(o['label'] for o in d['options'])})"
            for d in decisions.all_decisions("open", 20)
        )
        or "inbox empty"
    )


@tool(
    "get_journal",
    "The user's investing journal: why they hold each position, what would make them sell, conviction, and how each "
    "thesis has done vs the S&P 500 since they wrote it.",
)
def get_journal(args):
    from . import journal

    results = {r["symbol"]: r for r in journal.report()["rows"]}
    lines = []
    for e in journal.entries():
        r = results.get(e["symbol"], {})
        lines.append(
            f"- {e['symbol']} ({e['status']}, conviction {e['conviction']}/5, since {e.get('created', '')[:10]}): "
            f"{e['thesis'][:300]} | sell if: {e.get('sell_if') or '-'} | "
            f"return {r.get('return_pct')}% vs S&P {r.get('bench_pct')}%"
        )
    if missing := journal.missing(10):
        lines.append(f"No thesis yet: {', '.join(missing)}")
    return "\n".join(lines) or "journal empty"


# Alerts, reminders and paper trade ideas (nothing here places a real order)


@tool(
    "add_alert",
    "Set a stock alert for the user: notify them when a symbol goes above/below a price, or moves a % in a day. Use for "
    "requests like 'tell me if NVDA drops 5%' (move_pct=5, direction=down) or 'alert me if SOFI hits 20' (above=20).",
    {
        "symbol": arg("ticker, e.g. NVDA"),
        "above": arg("price level to alert above", optional=True, type_="number"),
        "below": arg("price level to alert below", optional=True, type_="number"),
        "move_pct": arg("alert when the day's move reaches this %", optional=True, type_="number"),
        "direction": arg("for move_pct: up, down or either (default)", optional=True),
        "note": arg("why they want it (shown in the alert)", optional=True),
    },
)
def add_alert(args):
    from . import alerts

    note = args.get("note", "")
    try:
        if args.get("above") is not None:
            a = alerts.add_price(args["symbol"], "above", args["above"], note)
        elif args.get("below") is not None:
            a = alerts.add_price(args["symbol"], "below", args["below"], note)
        elif args.get("move_pct") is not None:
            a = alerts.add_move(args["symbol"], args["move_pct"], args.get("direction") or "either", note)
        else:
            return "say above, below or move_pct"
    except ValueError as e:
        return f"couldn't do that: {e}"
    return f"alert #{a['id']} set: {alerts.describe(a)} (fires once, on their phone and PC)"


@tool(
    "add_reminder",
    "Remind the user of something at a date and time (phone + PC notification).",
    {
        "title": arg("what to remind them of"),
        "at": arg("when, as YYYY-MM-DDTHH:MM local time"),
        "note": arg("extra detail", optional=True),
    },
)
def add_reminder(args):
    from . import alerts

    try:
        a = alerts.add_reminder(args["title"], args["at"], args.get("note", ""))
    except ValueError as e:
        return f"couldn't do that: {e}"
    return f"reminder #{a['id']} set: {alerts.describe(a)}"


@tool("list_alerts", "Alerts and reminders the user has set (and which already fired).")
def list_alerts(args):
    from . import alerts

    return (
        "\n".join(
            f"#{a['id']} {alerts.describe(a)}" + (f" (fired {a['fired']})" if a.get("fired") else "")
            for a in alerts.all_alerts()
        )
        or "none set"
    )


@tool("delete_alert", "Delete one of the user's alerts or reminders by id.", {"id": arg("alert id", type_="integer")})
def delete_alert(args):
    from . import alerts

    return "deleted" if alerts.delete(int(args["id"])) else "no alert with that id"


@tool(
    "add_trade_idea",
    "Track a trade idea on paper (never a real order). It opens when the entry triggers and closes at the stop or "
    "target, so its paper result shows whether the idea was any good.",
    {
        "symbol": arg("ticker"),
        "direction": arg("long or short"),
        "thesis": arg("2-3 sentences: why, citing a dated source"),
        "entry": arg("price that triggers it (omit to start now)", optional=True, type_="number"),
        "entry_rule": arg("above or below: trigger when price goes above/below entry", optional=True),
        "stop": arg("price that proves the thesis wrong", optional=True, type_="number"),
        "target": arg("price target", optional=True, type_="number"),
        "review": arg("date to re-check it, YYYY-MM-DD", optional=True),
        "source": arg("who suggested it: you or hermes (default hermes)", optional=True),
        "links": arg("source links, separated by spaces", optional=True),
    },
)
def add_trade_idea(args):
    from .invest import ideas

    idea = {**args, "source": args.get("source") or "hermes", "links": str(args.get("links") or "").split()}
    try:
        i = ideas.add(idea)
    except (ValueError, KeyError) as e:
        return f"couldn't do that: {e}"
    start = f" from ${i['start_price']}" if i.get("start_price") else ""
    return f"idea #{i['id']} tracked: {i['symbol']} {i['direction']}, {i['status']}{start}"


@tool("get_trade_ideas", "Tracked trade ideas with their paper results, and the overall scorecard.")
def get_trade_ideas(args):
    from .invest import ideas

    rows = ideas.all_ideas()
    sc = ideas.scorecard(rows)
    head = (
        f"scorecard: {sc['closed']} closed, win rate {sc['win_rate']}%, avg {sc['avg_return']}%; "
        f"{sc['open']} open (avg {sc['open_avg']}%); {sc['watching']} waiting for entry"
    )
    return "\n".join(
        [head]
        + [
            f"#{i['id']} {i['symbol']} {i['direction']} [{i['status']}] paper {i.get('return_pct')}% entry {i.get('entry')} "
            f"stop {i.get('stop')} target {i.get('target')} review {i.get('review')}: {i['thesis'][:120]}"
            for i in rows[-25:]
        ]
    )


@tool(
    "discover_stocks",
    "Stocks from the WHOLE US market (Yahoo's market-wide screens: undervalued growth, undervalued large caps, growth "
    "tech, most active, big movers), scored, with why each showed up. Use it to find trade ideas outside the user's "
    "holdings and watchlist; names they already have are marked. Cached 3h.",
    {"limit": arg("how many (default 20, max 40)", optional=True, type_="number")},
)
def discover_stocks(args):
    from .invest import market

    rows = market.candidates(min(40, int(args.get("limit") or 20)))
    return f"As of {_date()} (prices from Yahoo screens):\n" + (market.brief(rows) or "no results right now")


# Research desk data (written by invest/loop.py)


@tool(
    "get_events",
    "Upcoming earnings, ex-dividend dates and Fed meetings for the user's stocks.",
    {"days": arg("how many days ahead (default 30)", optional=True, type_="integer")},
)
def get_events(args):
    from .invest import market

    return (
        "\n".join(
            f"- {e['date']}: {e['title']}"
            + (" (he holds it)" if e.get("held") else "")
            + (f" · {e['detail']}" if e.get("detail") else "")
            for e in market.upcoming(int(args.get("days") or 30))
        )
        or "nothing in that window"
    )


@tool(
    "get_filings",
    "Recent SEC filings (8-K, 10-Q, insider trades...) for the user's stocks.",
    {"symbol": arg("only this ticker", optional=True)},
)
def get_filings(args):
    from .invest import market

    rows = market.read(market.FILINGS, {}).get("items", [])
    if args.get("symbol"):
        rows = [f for f in rows if f["symbol"] == str(args["symbol"]).upper()]
    return "\n".join(f"- {f['date']} {f['symbol']} {f['form']}: {f['summary']} {f['url']}" for f in rows[:25]) or (
        "no recent filings"
    )


@tool(
    "get_screens",
    "Today's unusual moves in the user's holdings and watchlist: volume spikes, 52-week highs/lows, gaps, RSI extremes.",
)
def get_screens(args):
    from .invest import market

    d = market.read(market.SCREENS, {})
    rows = "\n".join(f"- {x['symbol']}{' (held)' if x['held'] else ''}: {x['text']}" for x in d.get("items", []))
    return f"(as of {d.get('asof')})\n" + (rows or "nothing unusual")


@tool("get_risk", "Portfolio risk checks: concentration, sector exposure, correlated holdings, drawdown.")
def get_risk(args):
    from .invest import ideas, market

    d = market.read(ideas.RISK, {})
    if not d:
        return "not checked yet"
    lines = [f"(as of {d.get('asof')}, holdings synced {d.get('synced_at')})"]
    lines += [f"- {f['level']}: {f['text']}" for f in d.get("findings", [])] or ["- no warnings"]
    lines.append("sectors: " + ", ".join(f"{s['name']} {s['pct']}%" for s in d.get("sectors", [])))
    if dd := d.get("drawdown"):
        lines.append(f"drawdown: {dd['current']}% from the 6-month peak ({dd['peak_date']}), worst {dd['max']}%")
    return "\n".join(lines)


@tool(
    "get_stock_news",
    "Recent breaking stories that mention the user's holdings or watchlist, with why they matter.",
    {"symbol": arg("only this ticker", optional=True)},
)
def get_stock_news(args):
    from . import breaking

    rows = [i for i in breaking.get()["items"] if i.get("tickers")]
    if args.get("symbol"):
        rows = [i for i in rows if str(args["symbol"]).upper() in i["tickers"]]
    return (
        "\n".join(
            f"- [{', '.join(i['tickers'])}] {i['title']} ({i.get('found')}) — {i.get('why') or ''}" for i in rows[:20]
        )
        or "no recent stories about their stocks"
    )


@tool(
    "propose_dashboard_change",
    "Ask for a change to the dashboard itself (a new card, a tweak, a fix). It's built in a sandbox copy by the code "
    "agent; the user gets a preview link and Apply/Reject in #alerts. Nothing changes until they tap Apply.",
    {"request": arg("the change, described in a few sentences")},
)
def propose_dashboard_change(args):
    import urllib.error
    import urllib.request

    # The build runs inside the dashboard server (this process ends with the chat), so hand it over by HTTP.
    body = json.dumps({"request": args["request"]}).encode()
    req = urllib.request.Request("http://127.0.0.1:8787/api/selfedit", body, {"Content-Type": "application/json"})
    try:
        p = json.loads(urllib.request.urlopen(req, timeout=20).read())
    except urllib.error.HTTPError as e:
        return f"couldn't start it: {json.loads(e.read() or b'{}').get('detail', e.reason)}"
    return f"Building it as proposal {p['id']} in a sandbox copy. He'll get Apply/Reject with a preview when it's ready (a few minutes)."


# The MCP protocol


def offered():
    """The tools this connection may use: everything, minus the admin-only ones unless this is the admin bot."""
    admin = os.environ.get("DASH_MCP_ROLE") == "admin"
    return {n: t for n, t in TOOLS.items() if admin or n not in ADMIN_ONLY}


def _schema(t):
    params = {k: {kk: vv for kk, vv in v.items() if kk != "optional"} for k, v in t.params.items()}
    required = [k for k, v in t.params.items() if not v.get("optional")]
    return {
        "name": t.name,
        "description": t.description,
        "inputSchema": {"type": "object", "properties": params, "required": required},
    }


def handle(msg, tools):
    """Answer one JSON-RPC message. Notifications (no id) get no reply."""
    method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if mid is None:
        return None
    if method == "initialize":
        result = {
            "protocolVersion": params.get("protocolVersion") or PROTOCOL,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "dashboard", "version": "1"},
            "instructions": "The user's personal dashboard: their tasks, calendar, email, market quotes, portfolio, news "
            "and brief. Put a date on market or news info.",
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [_schema(t) for t in tools.values()]}
    elif method == "tools/call":
        t = tools.get(params.get("name"))
        if not t:
            return {
                "jsonrpc": "2.0",
                "id": mid,
                "error": {"code": -32602, "message": f"unknown tool {params.get('name')}"},
            }
        try:
            text, failed = str(t.fn(params.get("arguments") or {})), False
        except Exception as e:
            text, failed = f"error: {type(e).__name__}: {e}", True
        result = {"content": [{"type": "text", "text": text}], "isError": failed}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"unknown method {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    tools = offered()
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if (reply := handle(msg, tools)) is not None:
            sys.stdout.write(json.dumps(reply, default=str) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
