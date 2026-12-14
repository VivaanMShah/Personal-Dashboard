"""Tasks from one Notion database: read open ones, add new ones, mark them done."""
import time
from datetime import datetime

import requests

API = "https://api.notion.com/v1"
_meta_cache = {"at": 0, "val": None}


def _text(prop):
    if not prop:
        return ""
    t = prop.get("type")
    if t in ("title", "rich_text"):
        return "".join(x.get("plain_text", "") for x in prop.get(t, []))
    if t in ("status", "select"):
        return (prop.get(t) or {}).get("name", "")
    if t == "checkbox":
        return "Done" if prop.get("checkbox") else ""
    if t == "date":
        return (prop.get("date") or {}).get("start", "")
    return ""


def _conf(cfg):
    n = cfg.get("notion", {})
    if not (n.get("token") and n.get("database_id")):
        raise RuntimeError("Notion not set up (add token + database_id)")
    return n


def _headers(n):
    return {"Authorization": f"Bearer {n['token']}", "Notion-Version": "2022-06-28"}


def _check(r):
    if r.status_code >= 400:
        try:
            msg = r.json().get("message", r.text)
        except Exception:
            msg = r.text
        if r.status_code == 403:
            msg = "The Notion integration can't edit this database. In notion.so/my-integrations, turn on Update and Insert content."
        raise RuntimeError(f"Notion {r.status_code}: {msg}"[:300])
    return r.json()


def fetch(cfg):
    n = _conf(cfg)
    out, cursor = [], None
    done = {v.lower() for v in n.get("done_values", [])}
    for _ in range(5):  # up to 500 rows
        body = {"page_size": 100, **({"start_cursor": cursor} if cursor else {})}
        r = requests.post(f"{API}/databases/{n['database_id']}/query", headers=_headers(n), json=body, timeout=20)
        r.raise_for_status()
        data = r.json()
        for page in data.get("results", []):
            props = page.get("properties", {})
            status = _text(props.get(n.get("status_prop", "Status")))
            if status.lower() in done:
                continue
            out.append({
                "source": "notion", "id": page.get("id"),
                "title": _text(props.get(n.get("title_prop", "Name"))) or "(untitled)",
                "due": _text(props.get(n.get("date_prop", "Due"))) or None,
                "status": status, "url": page.get("url"),
                "priority": _text(props.get(n.get("priority_prop", "Priority"))) or None,
                "type": _text(props.get(n.get("type_prop", "Task Type"))) or None,
            })
        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")
    return sorted(out, key=lambda x: (x["due"] is None, x["due"] or ""))


def meta(cfg):
    """Column kinds and the choices for Status / Priority / Task Type (cached 10 min)."""
    if _meta_cache["val"] and time.time() - _meta_cache["at"] < 600:
        return _meta_cache["val"]
    n = _conf(cfg)
    r = requests.get(f"{API}/databases/{n['database_id']}", headers=_headers(n), timeout=20)
    props = _check(r).get("properties", {})

    def opts(name):
        p = props.get(name) or {}
        return [o["name"] for o in (p.get(p.get("type"), {}) or {}).get("options", [])] if p.get("type") in ("select", "status") else []

    sp = n.get("status_prop", "Status")
    val = {
        "title": n.get("title_prop", "Name"),
        "status_kind": (props.get(sp) or {}).get("type"),
        "statuses": opts(sp),
        "priorities": opts(n.get("priority_prop", "Priority")),
        "types": opts(n.get("type_prop", "Task Type")),
        "has_date": (props.get(n.get("date_prop", "Due")) or {}).get("type") == "date",
    }
    _meta_cache.update(at=time.time(), val=val)
    return val


def _date(due):
    """'2026-12-04T15:00' (your local time) -> ISO with offset so Notion doesn't read it as UTC."""
    if not due:
        return None
    if "T" not in due:
        return {"start": due[:10]}
    return {"start": datetime.fromisoformat(due).astimezone().isoformat(timespec="minutes")}


def _status_value(kind, name):
    if kind == "checkbox":
        return {"checkbox": name == "Done"}
    return {kind or "status": {"name": name}}


def create(cfg, title, due=None, priority=None, task_type=None):
    n = _conf(cfg)
    m = meta(cfg)
    props = {m["title"]: {"title": [{"text": {"content": title.strip()[:200]}}]}}
    if due and m["has_date"]:
        props[n.get("date_prop", "Due")] = {"date": _date(due)}
    if priority and priority in m["priorities"]:
        props[n.get("priority_prop", "Priority")] = {"select": {"name": priority}}
    if task_type and task_type in m["types"]:
        props[n.get("type_prop", "Task Type")] = {"select": {"name": task_type}}
    start = n.get("new_status")
    if start and (start in m["statuses"]):
        props[n.get("status_prop", "Status")] = _status_value(m["status_kind"], start)
    r = requests.post(f"{API}/pages", headers=_headers(n), json={"parent": {"database_id": n["database_id"]}, "properties": props}, timeout=20)
    page = _check(r)
    return {"id": page.get("id"), "url": page.get("url")}


def set_status(cfg, page_id, status):
    n = _conf(cfg)
    m = meta(cfg)
    if m["status_kind"] != "checkbox" and m["statuses"] and status not in m["statuses"]:
        raise RuntimeError(f"Notion has no status called {status!r}")
    body = {"properties": {n.get("status_prop", "Status"): _status_value(m["status_kind"], status)}}
    _check(requests.patch(f"{API}/pages/{page_id}", headers=_headers(n), json=body, timeout=20))
    return True


def done_status(cfg):
    """The status that means finished: first of done_values that the database actually has."""
    m = meta(cfg)
    for v in cfg["notion"].get("done_values", ["Done"]):
        if m["status_kind"] == "checkbox" or v in m["statuses"]:
            return v
    return "Done"


def update(cfg, page_id, title=None, due=..., status=None, priority=..., task_type=...):
    """Edit one task like you would in Notion. `...` = leave as is; None for due/priority/type clears it."""
    n = _conf(cfg)
    m = meta(cfg)
    props = {}
    if title is not None:
        if not title.strip():
            raise RuntimeError("title can't be empty")
        props[m["title"]] = {"title": [{"text": {"content": title.strip()[:200]}}]}
    if due is not ... and m["has_date"]:
        props[n.get("date_prop", "Due")] = {"date": _date(due) if due else None}
    if status is not None:
        if m["status_kind"] != "checkbox" and m["statuses"] and status not in m["statuses"]:
            raise RuntimeError(f"Notion has no status called {status!r}")
        props[n.get("status_prop", "Status")] = _status_value(m["status_kind"], status)
    if priority is not ...:
        if priority and priority not in m["priorities"]:
            raise RuntimeError(f"Notion has no priority called {priority!r}")
        props[n.get("priority_prop", "Priority")] = {"select": {"name": priority} if priority else None}
    if task_type is not ...:
        if task_type and task_type not in m["types"]:
            raise RuntimeError(f"Notion has no type called {task_type!r}")
        props[n.get("type_prop", "Task Type")] = {"select": {"name": task_type} if task_type else None}
    if not props:
        return False
    _check(requests.patch(f"{API}/pages/{page_id}", headers=_headers(n), json={"properties": props}, timeout=20))
    return True
