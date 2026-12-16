"""Decision inbox: the few things that need your call, as a queue. One tap and the dashboard does it.

collect() (every 5 min) turns what the dashboard notices into decisions:
    email_reply     a real person's email unread for 2h+      -> Draft a reply (Hermes writes it; you send it yourself) / Dismiss
    idea_opened     a paper trade idea's entry triggered       -> Keep watching / Close it (paper)
    idea_review     a paper idea hit its review date           -> Keep / Close it (paper)
    task_stale      one of your own tasks is overdue           -> Done / Tomorrow / Drop
    journal         a new position has no written thesis       -> Write it (opens the journal) / Skip      (journal.py)
    selfedit        a dashboard change built from Discord      -> Apply / Reject                          (selfedit.py)

Each decision is data/decisions/<id>.json. Only safe actions run: nothing is sent, bought or sold. New decisions are pushed as
an alert (kind "decision") with one-tap links: /a/decide shows the decision and a confirm button (signed + expiring links,
and link-preview bots can't trigger it).
"""

import json
import re
import threading
from datetime import datetime, timedelta
from html import escape

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .config import DATA
from .tasks import _is_bot

# ---- Decision inbox: the few things that need your call, as a queue. One tap and the dashboard does it.
DIR = DATA / "decisions"
_lock = threading.RLock()
TTL_DAYS = {"selfedit": 7, "journal": 14}


def _path(did: str):
    if not re.fullmatch(r"[a-z0-9_-]{4,80}", did or ""):
        raise KeyError("bad decision id")
    return DIR / f"{did}.json"


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-")[:40] or "x"


def save(d: dict) -> dict:
    DIR.mkdir(parents=True, exist_ok=True)
    _path(d["id"]).write_text(json.dumps(d, indent=1, default=str), encoding="utf-8")
    return d


def get(did: str) -> dict:
    return json.loads(_path(did).read_text(encoding="utf-8"))


def all_decisions(status: str | None = None, limit: int = 60) -> list[dict]:
    if not DIR.exists():
        return []
    out = []
    for p in sorted(DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if status and d.get("status") != status:
            continue
        out.append(d)
    out.sort(key=lambda d: d.get("created", ""), reverse=True)
    out.sort(key=lambda d: d.get("status") != "open")  # stable: open first, newest first within each
    return out[:limit]


def create(
    kind: str,
    key: str,
    title: str,
    why: str,
    options: list[dict],
    ctx: dict | None = None,
    link: str | None = None,
    now: datetime | None = None,
    notify: bool = True,
    cfg: dict | None = None,
) -> dict | None:
    """Add a decision unless one with this key already exists (any status). options: [{"id", "label", "action"?, "style"?}]."""
    now = now or datetime.now()
    did = f"{kind}-{_slug(key)}"[:80].strip("-")
    with _lock:
        if _path(did).exists():
            return None
        d = save(
            {
                "id": did,
                "kind": kind,
                "key": key,
                "title": title[:200],
                "why": why[:1500],
                "options": options,
                "ctx": ctx or {},
                "link": link,
                "status": "open",
                "created": now.isoformat(timespec="seconds"),
                "expires": (now + timedelta(days=TTL_DAYS.get(kind, 3))).isoformat(timespec="seconds"),
            }
        )
    if notify:
        _notify(d, cfg, now)
    return d


def _notify(d, cfg, now):
    from . import alerts
    from .config import load

    cfg = cfg or load()
    base = alerts.public_url(cfg)
    lines = [d["why"]]
    if base:
        for o in d["options"]:
            lines.append(f"{o['label']}: <{base}/a/decide?t={alerts.sign({'d': d['id'], 'o': o['id']}, days=7)}>")
        lines.append(f"All decisions: <{base}/#today>")
    alerts.push(
        {
            "kind": "decision",
            "key": f"dec|{d['id']}",
            "title": f"Decide: {d['title']}",
            "message": d["why"][:300],
            "long": "\n".join(lines),
        },
        cfg,
        now,
        quiet_ok=d["kind"] == "selfedit",
    )


# ---------------- deciding ----------------
def decide(did: str, option: str, now: datetime | None = None) -> dict:
    """Run the chosen option's action and close the decision. Raises KeyError / ValueError on a bad choice."""
    now = now or datetime.now()
    with _lock:
        d = get(did)
        if d["status"] != "open":
            return d
        o = next((x for x in d["options"] if x["id"] == option), None)
        if not o:
            raise ValueError("no such option")
        d.update(status="running", choice=option)
        save(d)
    try:
        result = ACTIONS.get(o.get("action") or "ack", _ack)(d, o, now)
        d.update(status="done", result=result or o["label"])
    except Exception as e:
        d.update(status="failed", result=f"{type(e).__name__}: {e}"[:400])
    d["decided"] = now.isoformat(timespec="seconds")
    return save(d)


def _ack(d, o, now):
    return o["label"]


def _draft(d, o, now):
    from .hermes import jobs

    note = jobs.submit("draft", email=d["ctx"].get("email"), notify=True)
    return f"Hermes is drafting a reply (note {note['id']}). It shows under the email when it's ready; you send it yourself."


def _idea_close(d, o, now):
    from .invest import ideas

    i = ideas.update(int(d["ctx"]["idea_id"]), {"status": "closed"}, now)
    r = i.get("return_pct")
    return f"Closed on paper{f' at {r:+.1f}%' if r is not None else ''}."


def _task(d, o, now):
    from . import tasks

    tid = int(d["ctx"]["task_id"])
    if o["id"] == "done":
        tasks.set_done(tid, True)
        return "Marked done."
    if o["id"] == "tomorrow":
        due = (now + timedelta(days=1)).replace(hour=23, minute=59, second=0, microsecond=0)
        tasks.set_due(tid, due.isoformat(timespec="minutes"))
        return f"Moved to {due:%a %b %d}, 11:59 PM."
    if o["id"] == "drop":
        tasks.delete_task(tid)
        return "Dropped."
    raise ValueError("unknown task option")


def _selfedit(d, o, now):
    from . import selfedit

    return selfedit.apply(d["ctx"]["proposal"]) if o["id"] == "apply" else selfedit.reject(d["ctx"]["proposal"])


def _journal_skip(d, o, now):
    from . import journal

    journal.skip(d["ctx"]["symbol"])
    return "Skipped. It won't ask about this position again."


ACTIONS = {
    "ack": _ack,
    "draft": _draft,
    "idea_close": _idea_close,
    "task": _task,
    "selfedit": _selfedit,
    "journal_skip": _journal_skip,
}


# ---------------- collecting ----------------
def collect(now: datetime | None = None, snap: dict | None = None, cfg: dict | None = None) -> list[dict]:
    """Look for new decisions and expire stale ones. Returns the new ones."""
    now = now or datetime.now()
    if snap is None:
        from . import refresh

        snap = refresh.live_snapshot() or {}
    new = []
    for fn in (_emails, _ideas, _tasks, _journal):
        try:
            new += [d for d in fn(now, snap, cfg) if d]
        except Exception:
            pass
    _expire(now, snap)
    return new


def _emails(now, snap, cfg):
    out = []
    for m in snap.get("email", []):
        if not m.get("unread") or not m.get("id"):
            continue
        try:
            age = now - datetime.fromisoformat(str(m.get("date")).replace("Z", "+00:00")).astimezone().replace(
                tzinfo=None
            )
        except Exception:
            continue
        if timedelta(hours=2) <= age <= timedelta(days=3):
            who = (m.get("from") or "someone").split("<")[0].strip()
            out.append(
                create(
                    "email_reply",
                    m["id"],
                    f"Reply to {who}?",
                    f'"{m.get("title")}" has been unread for '
                    f"{int(age.total_seconds() // 3600)}h. {m.get('summary') or m.get('snippet') or ''}".strip(),
                    [
                        {"id": "draft", "label": "Draft a reply", "action": "draft", "style": "acc"},
                        {"id": "skip", "label": "Dismiss"},
                    ],
                    ctx={
                        "email": {
                            k: m.get(k)
                            for k in ("id", "title", "from", "from_email", "snippet", "summary", "url", "date")
                        }
                    },
                    link=m.get("url"),
                    now=now,
                    cfg=cfg,
                )
            )
    return out


def _ideas(now, snap, cfg):
    from .invest import ideas

    out = []
    for i in ideas.all_ideas():
        if (
            i.get("status") == "open"
            and i.get("opened_at")
            and i.get("entry")
            and datetime.fromisoformat(i["opened_at"]) > now - timedelta(days=2)
        ):
            out.append(
                create(
                    "idea_opened",
                    f"{i['id']}-{i['opened_at']}",
                    f"{i['symbol']} paper idea opened",
                    f"Entry triggered at ${i.get('open_price')}. Thesis: {i['thesis'][:240]}",
                    [
                        {"id": "keep", "label": "Keep it open", "style": "acc"},
                        {"id": "close", "label": "Close it (paper)", "action": "idea_close"},
                    ],
                    ctx={"idea_id": i["id"]},
                    link="#heatmap",
                    now=now,
                    cfg=cfg,
                )
            )
        if i.get("status") in ("open", "watching") and i.get("review_sent"):
            out.append(
                create(
                    "idea_review",
                    f"{i['id']}-{i['review_sent']}",
                    f"Review your {i['symbol']} idea",
                    f"Its review date came. Paper return {i.get('return_pct') if i.get('return_pct') is not None else '—'}%. "
                    f"Thesis: {i['thesis'][:240]}",
                    [
                        {"id": "keep", "label": "Still valid", "style": "acc"},
                        {"id": "close", "label": "Close it (paper)", "action": "idea_close"},
                    ],
                    ctx={"idea_id": i["id"]},
                    link="#heatmap",
                    now=now,
                    cfg=cfg,
                )
            )
    return out


def _tasks(now, snap, cfg):
    from . import tasks

    out = []
    for t in tasks.list_tasks():
        if not t.get("due") or t.get("done"):
            continue
        try:
            due = datetime.fromisoformat(t["due"])
        except ValueError:
            continue
        if now - due >= timedelta(hours=12):
            out.append(
                create(
                    "task_stale",
                    f"{t['id']}-{t['due']}",
                    f'"{t["title"]}" is overdue',
                    f"It was due {due:%a %b %d, %I:%M %p}. Done, push it to tomorrow, or drop it?".replace(" 0", " "),
                    [
                        {"id": "done", "label": "Done", "action": "task", "style": "acc"},
                        {"id": "tomorrow", "label": "Tomorrow", "action": "task"},
                        {"id": "drop", "label": "Drop it", "action": "task"},
                    ],
                    ctx={"task_id": t["id"]},
                    now=now,
                    cfg=cfg,
                )
            )
    return out


def _journal(now, snap, cfg):
    from . import journal

    return [
        create(
            "journal",
            sym,
            f"Why did you buy {sym}?",
            f"{sym} is a new position with no written thesis. Write down why you "
            "bought it and what would make you sell, so the dashboard can check it against earnings, filings and big moves.",
            [
                {"id": "write", "label": "Write it", "style": "acc"},
                {"id": "skip", "label": "Skip", "action": "journal_skip"},
            ],
            ctx={"symbol": sym},
            link=f"#heatmap?journal={sym}",
            now=now,
            cfg=cfg,
        )
        for sym in journal.missing()
    ]


def _expire(now, snap):
    unread = {m.get("id") for m in snap.get("email", []) if m.get("unread")}
    from . import tasks

    open_tasks = {t["id"] for t in tasks.list_tasks()}
    for d in all_decisions("open", limit=500):
        gone = (d["kind"] == "email_reply" and d["ctx"].get("email", {}).get("id") not in unread) or (
            d["kind"] == "task_stale" and d["ctx"].get("task_id") not in open_tasks
        )
        if gone or d.get("expires", "9") < now.isoformat():
            d.update(
                status="expired",
                decided=now.isoformat(timespec="seconds"),
                result="Handled elsewhere" if gone else "Expired",
            )
            save(d)


# ---- Decision inbox: list and decide (/api/decisions), plus the one-tap pages that Discord/phone links open (/a/decide).
router = APIRouter()


@router.get("/api/decisions")
def list_(status: str = "open", limit: int = 30):
    items = all_decisions(None if status == "all" else status, min(max(limit, 1), 200))
    return {"decisions": items, "open": sum(1 for d in all_decisions("open", 500))}


@router.post("/api/decisions/collect")
def api_collect():
    return {"new": collect()}


class DecideIn(BaseModel):
    option: str


@router.post("/api/decisions/{did}")
def api_decide(did: str, body: DecideIn):
    try:
        return decide(did, body.option)
    except KeyError:
        raise HTTPException(404, "no such decision")
    except ValueError as e:
        raise HTTPException(400, str(e))


_PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Decision</title><style>
body{{font:16px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;background:#0e1014;color:#e9ebef;margin:0;display:grid;place-items:center;min-height:100vh}}
.c{{background:#16191f;border:1px solid #2a2f38;border-radius:18px;padding:24px;max-width:440px;width:calc(100% - 32px)}}
h1{{font-size:20px;margin:0 0 8px}} p{{color:#9aa1ad;white-space:pre-wrap;margin:0 0 18px}} .k{{font-size:12px;color:#697080;text-transform:uppercase;letter-spacing:.05em}}
button,a.b{{display:block;width:100%;box-sizing:border-box;margin-top:10px;padding:13px;border-radius:12px;border:1px solid #2a2f38;background:#1d2128;color:#e9ebef;
font:600 16px system-ui;text-align:center;text-decoration:none;cursor:pointer}} button.acc{{background:#f97316;border-color:#f97316;color:#0e1014}}
.ok{{color:#4ade80}} .bad{{color:#f87171}}
</style></head><body><div class="c">{body}</div></body></html>"""


def _page(body, code=200):
    return HTMLResponse(_PAGE.format(body=body), status_code=code)


@router.get("/a/decide", include_in_schema=False)
def decide_page(t: str = "", request: Request = None):
    """Opened from a Discord/phone link: shows the decision and a confirm button (nothing happens on GET)."""
    from . import alerts

    if _is_bot(request):
        return HTMLResponse("<p>Open this link in a browser.</p>")
    p = alerts.verify(t or "")
    if not p:
        return _page(
            '<h1>Link expired</h1><p>Open the dashboard to decide.</p><a class="b" href="../">Open dashboard</a>', 400
        )
    try:
        d = get(p["d"])
    except Exception:
        return _page("<h1>Not found</h1><p>This decision is gone.</p>", 404)
    o = next((x for x in d["options"] if x["id"] == p["o"]), None)
    if d["status"] != "open" or not o:
        return _page(
            f'<div class="k">{escape(d["kind"])}</div><h1>{escape(d["title"])}</h1><p>Already {escape(d["status"])}: '
            f'{escape(str(d.get("result") or ""))}</p><a class="b" href="../">Open dashboard</a>'
        )
    return _page(
        f'<div class="k">Decision</div><h1>{escape(d["title"])}</h1><p>{escape(d["why"])}</p>'
        f'<form method="post"><input type="hidden" name="t" value="{escape(t)}"><button class="acc">{escape(o["label"])}</button></form>'
        f'<a class="b" href="../">Open dashboard instead</a>'
    )


@router.post("/a/decide", include_in_schema=False)
def decide_post(t: str = Form("")):
    from . import alerts

    p = alerts.verify(t or "")
    if not p:
        return _page("<h1>Link expired</h1>", 400)
    try:
        d = decide(p["d"], p["o"])
    except (KeyError, ValueError) as e:
        return _page(f'<h1>Couldn\'t do that</h1><p class="bad">{escape(str(e))}</p>', 400)
    cls = "ok" if d["status"] == "done" else "bad"
    return _page(
        f'<div class="k">Decision</div><h1>{escape(d["title"])}</h1><p class="{cls}">{escape(str(d.get("result") or d["status"]))}</p>'
        f'<a class="b" href="../">Open dashboard</a>'
    )
