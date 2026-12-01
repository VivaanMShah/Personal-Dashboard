"""Open tasks from one Notion database."""
import requests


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


def fetch(cfg):
    n = cfg["notion"]
    if not (n.get("token") and n.get("database_id")):
        raise RuntimeError("Notion not set up (add token + database_id)")
    r = requests.post(
        f"https://api.notion.com/v1/databases/{n['database_id']}/query",
        headers={"Authorization": f"Bearer {n['token']}", "Notion-Version": "2022-06-28"},
        json={"page_size": 50},
        timeout=20,
    )
    r.raise_for_status()
    done = {v.lower() for v in n.get("done_values", [])}
    out = []
    for page in r.json().get("results", []):
        props = page.get("properties", {})
        status = _text(props.get(n.get("status_prop", "Status")))
        if status.lower() in done:
            continue
        out.append({
            "source": "notion", "title": _text(props.get(n.get("title_prop", "Name"))) or "(untitled)",
            "due": _text(props.get(n.get("date_prop", "Due"))) or None,
            "status": status, "url": page.get("url"),
        })
    return sorted(out, key=lambda x: (x["due"] is None, x["due"] or ""))
