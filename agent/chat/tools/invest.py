"""Tools for the research side of the dashboard: alerts you set in chat, trade ideas, events, filings,
screens, portfolio risk and news about your stocks. Hermes gets them through agent/mcp_server.py.
Nothing here trades: ideas are tracked on paper and alerts only notify."""
from ..policy import ASK
from .base import S, tool


def _err(e) -> str:
    return f"couldn't do that: {e}"


@tool("add_alert", "Set a stock alert for Vivaan: notify him when a symbol goes above/below a price, or moves a % in a day. "
      "Use for requests like 'tell me if NVDA drops 5%' (move_pct=5, direction=down) or 'alert me if SOFI hits 20' (above=20).",
      {"symbol": S("ticker, e.g. NVDA"), "above": S("price level to alert above", optional=True, type_="number"),
       "below": S("price level to alert below", optional=True, type_="number"),
       "move_pct": S("alert when the day's move reaches this %", optional=True, type_="number"),
       "direction": S("for move_pct: up, down or either (default)", optional=True),
       "note": S("why he wants it (shown in the alert)", optional=True)}, tier=ASK)
def add_alert(args, ctx):
    from ...alerts import custom
    try:
        if args.get("above") is not None:
            a = custom.add_price(args["symbol"], "above", args["above"], args.get("note", ""))
        elif args.get("below") is not None:
            a = custom.add_price(args["symbol"], "below", args["below"], args.get("note", ""))
        elif args.get("move_pct") is not None:
            a = custom.add_move(args["symbol"], args["move_pct"], args.get("direction") or "either", args.get("note", ""))
        else:
            return "say above, below or move_pct"
    except ValueError as e:
        return _err(e)
    return f"alert #{a['id']} set: {custom.describe(a)} (fires once, on his phone and PC)"


@tool("add_reminder", "Remind Vivaan of something at a date and time (phone + PC notification).",
      {"title": S("what to remind him of"), "at": S("when, as YYYY-MM-DDTHH:MM local time"),
       "note": S("extra detail", optional=True)}, tier=ASK)
def add_reminder(args, ctx):
    from ...alerts import custom
    try:
        a = custom.add_reminder(args["title"], args["at"], args.get("note", ""))
    except ValueError as e:
        return _err(e)
    return f"reminder #{a['id']} set: {custom.describe(a)}"


@tool("list_alerts", "Alerts and reminders Vivaan has set (and which already fired).")
def list_alerts(args, ctx):
    from ...alerts import custom
    rows = custom.all_alerts()
    return "\n".join(f"#{a['id']} {custom.describe(a)}" + (f" (fired {a['fired']})" if a.get("fired") else "") for a in rows) or "none set"


@tool("delete_alert", "Delete one of Vivaan's alerts or reminders by id.", {"id": S("alert id", type_="integer")}, tier=ASK)
def delete_alert(args, ctx):
    from ...alerts import custom
    return "deleted" if custom.delete(int(args["id"])) else "no alert with that id"


@tool("add_trade_idea", "Track a trade idea on paper (never a real order). It opens when the entry triggers and closes at the "
      "stop or target, so its paper result shows whether the idea was any good.",
      {"symbol": S("ticker"), "direction": S("long or short"), "thesis": S("2-3 sentences: why, citing a dated source"),
       "entry": S("price that triggers it (omit to start now)", optional=True, type_="number"),
       "entry_rule": S("above or below: trigger when price goes above/below entry", optional=True),
       "stop": S("price that proves the thesis wrong", optional=True, type_="number"),
       "target": S("price target", optional=True, type_="number"),
       "review": S("date to re-check it, YYYY-MM-DD", optional=True),
       "source": S("who suggested it: you or hermes (default hermes)", optional=True),
       "links": S("source links, separated by spaces", optional=True)})
def add_trade_idea(args, ctx):
    from ...invest import ideas
    a = dict(args)
    a["source"] = a.get("source") or "hermes"
    a["links"] = str(a.get("links") or "").split()
    try:
        i = ideas.add(a)
    except (ValueError, KeyError) as e:
        return _err(e)
    return (f"idea #{i['id']} tracked: {i['symbol']} {i['direction']}, {i['status']}"
            + (f" from ${i['start_price']}" if i.get("start_price") else ""))


@tool("discover_stocks", "Stocks from the WHOLE US market (Yahoo's market-wide screens: undervalued growth, undervalued large caps, "
      "growth tech, most active, big movers), scored, with why each showed up. Use it to find trade ideas outside Vivaan's "
      "holdings and watchlist; names he already has are marked. Cached 3h.",
      {"limit": S("how many (default 20, max 40)", optional=True, type_="number")})
def discover_stocks(args, ctx):
    from ...invest import discover
    rows = discover.candidates(min(40, int(args.get("limit") or 20)))
    from datetime import date
    return f"As of {date.today():%b %d, %Y} (prices from Yahoo screens):\n" + (discover.brief(rows) or "no results right now")


@tool("get_trade_ideas", "Tracked trade ideas with their paper results, and the overall scorecard.")
def get_trade_ideas(args, ctx):
    from ...invest import ideas
    rows = ideas.all_ideas()
    sc = ideas.scorecard(rows)
    head = (f"scorecard: {sc['closed']} closed, win rate {sc['win_rate']}%, avg {sc['avg_return']}%; "
            f"{sc['open']} open (avg {sc['open_avg']}%); {sc['watching']} waiting for entry")
    return head + "\n" + "\n".join(
        f"#{i['id']} {i['symbol']} {i['direction']} [{i['status']}] paper {i.get('return_pct')}% "
        f"entry {i.get('entry')} stop {i.get('stop')} target {i.get('target')} review {i.get('review')}: {i['thesis'][:120]}"
        for i in rows[-25:])


@tool("get_events", "Upcoming earnings, ex-dividend dates and Fed meetings for Vivaan's stocks.",
      {"days": S("how many days ahead (default 30)", optional=True, type_="integer")})
def get_events(args, ctx):
    from ...invest import events
    rows = events.upcoming(int(args.get("days") or 30))
    return "\n".join(f"- {e['date']}: {e['title']}{' (he holds it)' if e.get('held') else ''}"
                     f"{' · ' + e['detail'] if e.get('detail') else ''}" for e in rows) or "nothing in that window"


@tool("get_filings", "Recent SEC filings (8-K, 10-Q, insider trades...) for Vivaan's stocks.",
      {"symbol": S("only this ticker", optional=True)}, external=True)
def get_filings(args, ctx):
    from ...invest import filings, store
    rows = store.read(filings.FILE, {}).get("items", [])
    if args.get("symbol"):
        rows = [f for f in rows if f["symbol"] == str(args["symbol"]).upper()]
    return "\n".join(f"- {f['date']} {f['symbol']} {f['form']}: {f['summary']} {f['url']}" for f in rows[:25]) or "no recent filings"


@tool("get_screens", "Today's unusual moves in Vivaan's holdings and watchlist: volume spikes, 52-week highs/lows, gaps, RSI extremes.")
def get_screens(args, ctx):
    from ...invest import screens, store
    d = store.read(screens.FILE, {})
    return f"(as of {d.get('asof')})\n" + ("\n".join(f"- {x['symbol']}{' (held)' if x['held'] else ''}: {x['text']}"
                                                     for x in d.get("items", [])) or "nothing unusual")


@tool("get_risk", "Portfolio risk checks: concentration, sector exposure, correlated holdings, drawdown.")
def get_risk(args, ctx):
    from ...invest import risk, store
    d = store.read(risk.FILE, {})
    if not d:
        return "not checked yet"
    lines = [f"(as of {d.get('asof')}, holdings synced {d.get('synced_at')})"]
    lines += [f"- {f['level']}: {f['text']}" for f in d.get("findings", [])] or ["- no warnings"]
    lines.append("sectors: " + ", ".join(f"{s['name']} {s['pct']}%" for s in d.get("sectors", [])))
    if d.get("drawdown"):
        lines.append(f"drawdown: {d['drawdown']['current']}% from the 6-month peak ({d['drawdown']['peak_date']}), worst {d['drawdown']['max']}%")
    return "\n".join(lines)


@tool("get_stock_news", "Recent breaking stories that mention Vivaan's holdings or watchlist, with why they matter.",
      {"symbol": S("only this ticker", optional=True)}, external=True)
def get_stock_news(args, ctx):
    from ... import breaking
    rows = [i for i in breaking.get()["items"] if i.get("tickers")]
    if args.get("symbol"):
        rows = [i for i in rows if str(args["symbol"]).upper() in i["tickers"]]
    return "\n".join(f"- [{', '.join(i['tickers'])}] {i['title']} ({i.get('found')}) — {i.get('why') or ''}" for i in rows[:20]) \
        or "no recent stories about his stocks"
