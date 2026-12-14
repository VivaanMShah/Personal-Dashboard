"""Decision inbox: list and decide (/api/decisions), plus the one-tap pages that Discord/phone links open (/a/decide)."""
from html import escape

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .. import decisions
from .tasks import _is_bot

router = APIRouter()


@router.get("/api/decisions")
def list_(status: str = "open", limit: int = 30):
    items = decisions.all_decisions(None if status == "all" else status, min(max(limit, 1), 200))
    return {"decisions": items, "open": sum(1 for d in decisions.all_decisions("open", 500))}


@router.post("/api/decisions/collect")
def collect():
    return {"new": decisions.collect()}


class DecideIn(BaseModel):
    option: str


@router.post("/api/decisions/{did}")
def decide(did: str, body: DecideIn):
    try:
        return decisions.decide(did, body.option)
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
    from ..alerts import links
    if _is_bot(request):
        return HTMLResponse("<p>Open this link in a browser.</p>")
    p = links.verify(t or "")
    if not p:
        return _page('<h1>Link expired</h1><p>Open the dashboard to decide.</p><a class="b" href="../">Open dashboard</a>', 400)
    try:
        d = decisions.get(p["d"])
    except Exception:
        return _page("<h1>Not found</h1><p>This decision is gone.</p>", 404)
    o = next((x for x in d["options"] if x["id"] == p["o"]), None)
    if d["status"] != "open" or not o:
        return _page(f'<div class="k">{escape(d["kind"])}</div><h1>{escape(d["title"])}</h1><p>Already {escape(d["status"])}: '
                     f'{escape(str(d.get("result") or ""))}</p><a class="b" href="../">Open dashboard</a>')
    return _page(f'<div class="k">Decision</div><h1>{escape(d["title"])}</h1><p>{escape(d["why"])}</p>'
                 f'<form method="post"><input type="hidden" name="t" value="{escape(t)}"><button class="acc">{escape(o["label"])}</button></form>'
                 f'<a class="b" href="../">Open dashboard instead</a>')


@router.post("/a/decide", include_in_schema=False)
def decide_post(t: str = Form("")):
    from ..alerts import links
    p = links.verify(t or "")
    if not p:
        return _page("<h1>Link expired</h1>", 400)
    try:
        d = decisions.decide(p["d"], p["o"])
    except (KeyError, ValueError) as e:
        return _page(f'<h1>Couldn\'t do that</h1><p class="bad">{escape(str(e))}</p>', 400)
    cls = "ok" if d["status"] == "done" else "bad"
    return _page(f'<div class="k">Decision</div><h1>{escape(d["title"])}</h1><p class="{cls}">{escape(str(d.get("result") or d["status"]))}</p>'
                 f'<a class="b" href="../">Open dashboard</a>')
