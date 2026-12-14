"""Tools that read (and add to) your dashboard: tasks, brief, market, news, email, calendar, portfolio."""
import json
from datetime import datetime

from ..policy import ASK
from .base import S, tool

def _snap():
    """The same snapshot the page shows (your own tasks merged in live)."""
    from ...refresh import live_snapshot
    return live_snapshot()


@tool("get_time", "Current local date and time.")
def get_time(args, ctx):
    return datetime.now().strftime("%A %Y-%m-%d %H:%M")


@tool("get_tasks", "List open tasks (yours, Carmen, Notion, calendar). Optional keyword filter.",
      {"query": S("keyword to filter by", optional=True)})
def get_tasks(args, ctx):
    q = (args.get("query") or "").lower()
    rows = [t for t in _snap().get("tasks", []) if q in (t.get("title", "") + t.get("course", "")).lower()]
    return "\n".join(f"[{t['source']}{' #' + str(t['id']) if t['source'] == 'mine' else ''}] {t['title']}"
                     f" | due {t.get('due') or 'none'} {t.get('course') or ''}".rstrip() for t in rows[:40]) or "no tasks"


@tool("add_task", "Add a task to Vivaan's task list (his Notion Tasks List).",
      {"title": S("task title"), "due": S("due as YYYY-MM-DDTHH:MM", optional=True)}, tier=ASK)
def add_task(args, ctx):
    from ... import assistant
    where = assistant.add_task(args["title"], args.get("due"))
    return f"added \"{args['title']}\"" + (" to Notion" if where == "notion" else "")


@tool("complete_task", "Mark one of Vivaan's own tasks done by id.", {"id": S("task id", type_="integer")}, tier=ASK)
def complete_task(args, ctx):
    from ... import store
    store.set_done(int(args["id"]))
    return f"task #{args['id']} done"


@tool("get_brief", "Today's brief (written earlier from tasks, email and headlines).", external=True)
def get_brief(args, ctx):
    b = _snap().get("brief") or {}
    return f"(as of {b.get('at')})\n{b.get('text') or 'no brief yet'}"


@tool("get_market", "Index and watchlist prices with daily % change.")
def get_market(args, ctx):
    s = _snap()
    return "\n".join(f"{q['name']}: {q['price']} ({q['change_pct']:+.2f}%) as of {q.get('asof')}"
                     for q in s.get("market", []) + s.get("watchlist", []))


@tool("get_news", "Latest headlines. kind = market or world.",
      {"kind": S("market or world", optional=True)}, external=True)
def get_news(args, ctx):
    key = "news_world" if args.get("kind") == "world" else "news_market"
    return "\n".join(f"- {n['title']} ({n['source']}, {n.get('published', '')})" for n in _snap().get(key, [])[:12])


@tool("search_dashboard", "Search everything on Vivaan's dashboard (tasks, calendar, email, news, quotes, brief, holdings, "
      "ideas, alerts, watchlists, memory) and return the best matches. Use it for any question about his own stuff.",
      {"query": S("what to look for, in plain words"),
       "kind": S("optional: task, calendar, email, news, quote, brief, holding, idea, alert, market list, memory", optional=True)},
      external=True)
def search_dashboard(args, ctx):
    from .. import rag
    kinds = {args["kind"]} if args.get("kind") else None
    hits = rag.search(args["query"], _snap(), k=12, kinds=kinds)
    return rag.fmt(hits) or "nothing on the dashboard matches"


@tool("get_email", "Recent inbox email from real people (read and unread), newest first. Optional keyword filter.",
      {"query": S("keyword: sender, subject or topic", optional=True)}, external=True)
def get_email(args, ctx):
    q = (args.get("query") or "").lower()
    rows = [m for m in _snap().get("email", []) if q in f"{m.get('from')} {m.get('title')} {m.get('summary')}".lower()]
    return "\n".join(f"- {'UNREAD ' if m.get('unread', True) else ''}{m.get('from')}: {m.get('title')} ({m.get('date')})"
                     f"{' — ' + (m.get('summary') or m.get('snippet') or '') if (m.get('summary') or m.get('snippet')) else ''}"
                     for m in rows[:20]) or "no matching email"


@tool("get_calendar", "Upcoming Google Calendar events.")
def get_calendar(args, ctx):
    return "\n".join(f"- {e.get('title')} at {e.get('due')}" for e in _snap().get("calendar", [])) or "nothing scheduled"


@tool("get_portfolio", "Vivaan's Robinhood holdings (shares, average cost, cash) with today's prices where known.")
def get_portfolio(args, ctx):
    from ...config import DATA
    try:
        h = json.loads((DATA / "holdings.json").read_text(encoding="utf-8"))
    except Exception:
        return "no holdings synced"
    px = {q["symbol"]: q for q in _snap().get("market", []) + _snap().get("watchlist", [])}
    lines = [f"(synced {h.get('synced_at')}, {h.get('account')}) cash {h.get('cash')}"]
    for p in h.get("positions", []):
        q = px.get(p["symbol"])
        lines.append(f"- {p['symbol']}: {p['shares']} sh @ avg {p['avg_cost']}"
                     + (f", now {q['price']} ({q['change_pct']:+.2f}% today, as of {q.get('asof')})" if q else ""))
    return "\n".join(lines)


@tool("search_history", "Search everything the dashboard has ever seen (old headlines, emails, alerts, briefs, agent notes, chats, "
      "decisions, focus sessions) by keywords. Use for 'what did I...', 'when was...', 'last time...' questions.",
      {"query": S("keywords"), "kind": S("optional: headline, email, alert, brief, note, chat, task, decision, focus", optional=True)},
      external=True)
def search_history(args, ctx):
    from ... import history
    rows = history.search(args["query"], [args["kind"]] if args.get("kind") else None, 15) or \
        history.search(args["query"], [args["kind"]] if args.get("kind") else None, 15, any_word=True)
    return "\n".join(f"- [{r['kind']} {r['ts'][:10]}] {r['title']}{' — ' + r['snip'] if r.get('snip') else ''}" for r in rows) \
        or "nothing in history matches"


@tool("get_decisions", "Open items in Vivaan's decision inbox (emails to answer, overdue tasks, paper ideas to review, theses to write, "
      "dashboard changes to approve). He decides them himself on the dashboard or via the links.")
def get_decisions(args, ctx):
    from ... import decisions
    ds = decisions.all_decisions("open", 20)
    return "\n".join(f"- {d['title']}: {d['why'][:200]} (options: {', '.join(o['label'] for o in d['options'])})" for d in ds) or "inbox empty"


@tool("get_journal", "Vivaan's investing journal: why he holds each position, what would make him sell, conviction, and how each "
      "thesis has done vs the S&P 500 since he wrote it.")
def get_journal(args, ctx):
    from ... import journal
    rep = {r["symbol"]: r for r in journal.report()["rows"]}
    out = []
    for e in journal.entries():
        r = rep.get(e["symbol"], {})
        out.append(f"- {e['symbol']} ({e['status']}, conviction {e['conviction']}/5, since {e.get('created', '')[:10]}): {e['thesis'][:300]}"
                   f" | sell if: {e.get('sell_if') or '-'} | return {r.get('return_pct')}% vs S&P {r.get('bench_pct')}%")
    missing = journal.missing(10)
    return "\n".join(out + ([f"No thesis yet: {', '.join(missing)}"] if missing else [])) or "journal empty"


@tool("propose_dashboard_change", "Ask for a change to the dashboard itself (a new card, a tweak, a fix). It's built in a sandbox copy "
      "by the code agent; Vivaan gets a preview link and Apply/Reject in #alerts. Nothing changes until he taps Apply.",
      {"request": S("the change, described in a few sentences")})
def propose_dashboard_change(args, ctx):
    import urllib.error
    import urllib.request
    # the build runs in the dashboard server (this MCP process exits with the chat), so hand it over by HTTP
    req = urllib.request.Request("http://127.0.0.1:8787/api/selfedit", json.dumps({"request": args["request"]}).encode(),
                                 {"Content-Type": "application/json"})
    try:
        p = json.loads(urllib.request.urlopen(req, timeout=20).read())
    except urllib.error.HTTPError as e:
        return f"couldn't start it: {json.loads(e.read() or b'{}').get('detail', e.reason)}"
    return f"Building it as proposal {p['id']} in a sandbox copy. He'll get Apply/Reject with a preview when it's ready (a few minutes)."
