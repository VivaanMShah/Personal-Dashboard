"""Chat tab history on disk: one JSON file per chat in data/chats/, so chats survive a browser reset or a restart.

GET    /api/chats        all chats, newest first, plus `deleted` ids so a browser's local copy doesn't bring them back
PUT    /api/chats/{id}   save one chat (the page sends it a moment after it changes)
DELETE /api/chats/{id}   moves the file to data/chats/deleted/ (nothing is erased; delete that folder to clear it)
"""
import json
import os
import re
import time

from fastapi import APIRouter, HTTPException

from ..config import DATA

DIR = DATA / "chats"
TRASH = DIR / "deleted"
ID = re.compile(r"^[a-z0-9]{1,24}$")
MAX_BYTES = 5_000_000
router = APIRouter()


def _path(cid):
    if not ID.match(cid or ""):
        raise HTTPException(400, "bad chat id")
    return DIR / f"{cid}.json"


def all_chats():
    out = []
    for f in DIR.glob("*.json"):
        try:
            c = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(c, dict) and c.get("id") == f.stem:
                out.append(c)
        except Exception:
            continue  # a half-written or hand-edited file: skip it rather than break the tab
    return sorted(out, key=lambda c: c.get("at") or 0, reverse=True)


@router.get("/api/chats")
def list_chats():
    return {"chats": all_chats(), "deleted": deleted_ids()}


def deleted_ids():
    """Ids in the trash (files are named <id>-<time>.json) that have no live file again."""
    ids = {f.stem.rsplit("-", 1)[0] for f in TRASH.glob("*.json")} if TRASH.exists() else set()
    return sorted(i for i in ids if not (DIR / f"{i}.json").exists())


@router.put("/api/chats/{cid}")
def save_chat(cid: str, chat: dict):
    p = _path(cid)
    if chat.get("id") != cid or not isinstance(chat.get("messages"), list):
        raise HTTPException(400, "chat must have this id and a messages list")
    chat["messages"] = [{k: v for k, v in m.items() if k != "live"} for m in chat["messages"] if isinstance(m, dict)]
    body = json.dumps(chat, ensure_ascii=False)
    if len(body.encode()) > MAX_BYTES:
        raise HTTPException(413, "chat too large")
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(body, encoding="utf-8")
    os.replace(tmp, p)  # whole file or nothing, even if the server stops mid-write
    return {"ok": True, "saved": time.time()}


@router.delete("/api/chats/{cid}")
def delete_chat(cid: str):
    p = _path(cid)
    if p.exists():
        TRASH.mkdir(parents=True, exist_ok=True)
        os.replace(p, TRASH / f"{cid}-{int(time.time())}.json")
    return {"ok": True}
