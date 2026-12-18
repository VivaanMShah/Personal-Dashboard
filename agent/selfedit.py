"""Self-editing dashboard: "add a card that shows my GPU temp", asked from Discord (admin bot) or the page.

    propose(request)  copies the dashboard's code into data/selfedit/<id>/repo (no data, secrets, .git, node_modules),
                      runs OpenCode (Code mode) there headless, then builds the page in the copy so you can open a live
                      preview at /preview/<id>/. Only file edits inside the copy are approved automatically; any shell
                      command or path outside the copy is denied.
    decision          you get Apply / Reject (decisions.py) with the list of changed files and the preview link.
    apply             writes the changed files into the real dashboard (refusing if you edited the same file since),
                      rebuilds the page if web files changed, and restarts the server if Python changed.
    reject            deletes the copy.

Nothing is committed to git. Proposals live in data/selfedit/<id>/proposal.json.
"""

import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
from datetime import datetime
from pathlib import Path

from .config import DATA, ROOT

DIR = DATA / "selfedit"
SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "data",
    "secrets",
    ".next",
    "out",
    "__pycache__",
    ".idea",
    ".claude",
    ".pytest_cache",
}
SKIP_FILES = {"config.toml", ".env"}
TEXT = {".py", ".jsx", ".js", ".mjs", ".css", ".md", ".toml", ".json", ".html", ".txt", ".yml", ".yaml"}
WRITE_TOOLS = re.compile(r"\b(edit|write|patch|multiedit|create)\b", re.I)
_lock = threading.Lock()
_running = {"id": None}


def _files(root: Path) -> dict[str, str]:
    """relative path -> sha1 of every source file the copy holds."""
    out = {}
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in SKIP_DIRS]
        for f in fns:
            p = Path(dp) / f
            if p.suffix.lower() in TEXT and f not in SKIP_FILES and p.stat().st_size < 1_000_000:
                out[p.relative_to(root).as_posix()] = hashlib.sha1(p.read_bytes()).hexdigest()
    return out


def _copy(dst: Path) -> dict[str, str]:
    files = _files(ROOT)
    for rel in files:
        t = dst / rel
        t.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, t)
    nm = ROOT / "web-next" / "node_modules"
    if nm.exists() and os.name == "nt":  # the copy builds with the real node_modules (a junction, no copy)
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(dst / "web-next" / "node_modules"), str(nm)], capture_output=True
        )
    # its own (empty) git repo, so OpenCode treats the copy as the project root instead of walking up to the real repo
    subprocess.run(
        ["git", "init", "-q"], cwd=dst, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )
    return files


def _path(pid: str) -> Path:
    if not re.fullmatch(r"[a-z0-9-]{6,40}", pid or ""):
        raise KeyError("bad proposal id")
    return DIR / pid / "proposal.json"


def get(pid: str) -> dict:
    return json.loads(_path(pid).read_text(encoding="utf-8"))


def _save(p: dict) -> dict:
    _path(p["id"]).parent.mkdir(parents=True, exist_ok=True)
    _path(p["id"]).write_text(json.dumps(p, indent=1), encoding="utf-8")
    return p


def proposals(limit: int = 20) -> list[dict]:
    if not DIR.exists():
        return []
    out = []
    for d in sorted(DIR.iterdir(), reverse=True):
        try:
            out.append(get(d.name))
        except Exception:
            pass
    return out[:limit]


def propose(request: str, source: str = "page", wait: bool = False) -> dict:
    """Start building a change. Returns the proposal (status "building"); a decision follows when it's ready."""
    request = (request or "").strip()[:2000]
    if len(request) < 8:
        raise ValueError("describe the change in a sentence")
    with _lock:
        if _running["id"]:
            raise RuntimeError(f"another change is still being built ({_running['id']})")
        pid = datetime.now().strftime("%Y%m%d-%H%M%S")
        _running["id"] = pid
    p = _save(
        {
            "id": pid,
            "request": request,
            "source": source,
            "status": "building",
            "created": datetime.now().isoformat(timespec="seconds"),
            "log": [],
        }
    )
    t = threading.Thread(target=_build, args=(pid,), daemon=True, name=f"selfedit-{pid}")
    t.start()
    if wait:
        t.join()
        return get(pid)
    return p


def _inside(root: Path, args: dict) -> bool:
    """Every path argument (path-named keys, or any absolute-looking value) resolves inside the copy."""
    base = root.resolve()
    for k, v in (args or {}).items():
        vals = v if isinstance(v, list) else [v]
        for x in vals:
            if not isinstance(x, str) or not x:
                continue
            pathy = re.search(r"path|file|dir", k, re.I) or re.match(r"^([A-Za-z]:[\\/]|[\\/]|\.\.)", x)
            if not pathy:
                continue
            p = Path(x)
            try:
                (p if p.is_absolute() else base / p).resolve().relative_to(base)
            except ValueError:
                return False
    return True


def _build(pid: str, session_factory=None):
    from .hermes import chat

    p = get(pid)
    work = DIR / pid / "repo"
    log = p["log"]
    try:
        base = _copy(work)
        p["base"] = base
        _save(p)
        s = (session_factory or chat.AgentSession)(f"selfedit-{pid}")
        allowed, denied = [], []

        def emit(ev):
            if ev.get("type") == "tool" and ev.get("status") == "pending":
                args = ev.get("args") if isinstance(ev.get("args"), dict) else {}
                what = f"{ev.get('tool') or ''} {ev.get('reason') or ''}"
                shell = "command" in args or re.search(
                    r"\b(bash|shell|run|command|exec|terminal|webfetch|fetch)\b", what, re.I
                )
                paths = re.findall(r"[A-Za-z]:[\\/][^\s\"'<>|*?]*", what)  # e.g. "Wants to: C:\...\repo\web-next\"
                writes = WRITE_TOOLS.search(what) or any(k in args for k in ("filePath", "file_path", "path")) or paths
                ok = bool(writes) and not shell and _inside(work, args) and _inside(work, {"path": paths})
                (allowed if ok else denied).append(what.strip()[:80])
                threading.Thread(target=s.resolve, args=(ev["id"], "approve" if ok else "deny"), daemon=True).start()
            elif ev.get("type") == "error":
                log.append(f"error: {ev.get('message')}"[:300])

        prompt = (
            f"You are editing a copy of my personal dashboard (FastAPI backend in agent/, Next.js page in web-next/). "
            f"Read docs/DETAILS.md and CLAUDE.md first for the layout. Make this change, keeping the existing style and patterns:\n\n"
            f"{request_text(p)}\n\nRules: only edit files; you can't run commands (they're denied), so don't try. Keep it small. "
            "When done, reply with a short summary of what you changed and which files."
        )
        try:
            s.run("code", prompt, [], str(work), emit)
            reply = s.history[-1]["content"] if s.history and s.history[-1]["role"] == "assistant" else ""
        finally:
            s.close()
        try:  # undo UTF-8 read as cp1252 ("â€”" -> "—") if the agent's reply came through mangled
            reply = reply.encode("cp1252").decode("utf-8") if reply and "â€" in reply else reply
        except UnicodeError:
            pass
        p.update(summary=(reply or "").strip()[:2000], allowed=allowed, denied=denied)
        changed = _diff(p, work)
        if not changed:
            p.update(status="empty", finished=datetime.now().isoformat(timespec="seconds"))
            _save(p)
            _cleanup(pid)
            _tell(
                p,
                "No files changed",
                f"OpenCode didn't change anything for: {p['request'][:200]}\n{p.get('summary', '')[:300]}",
            )
            return
        if any(c["path"].startswith("web-next/") for c in changed):
            p["preview_build"] = _npm_build(work / "web-next", log)
        p.update(status="ready", finished=datetime.now().isoformat(timespec="seconds"))
        _save(p)
        _decision(p)
    except Exception as e:
        p.update(
            status="failed",
            error=f"{type(e).__name__}: {e}"[:400],
            finished=datetime.now().isoformat(timespec="seconds"),
        )
        _save(p)
        _cleanup(pid)
        _tell(p, "Dashboard change failed", p["error"])
    finally:
        _running["id"] = None


def request_text(p):
    return p["request"]


def _diff(p, work: Path) -> list[dict]:
    base, now = p["base"], _files(work)
    changed = []
    for rel in sorted(set(base) | set(now)):
        if base.get(rel) == now.get(rel):
            continue
        old = (
            (ROOT / rel).read_text(encoding="utf-8", errors="replace").splitlines(keepends=True) if rel in base else []
        )
        new = (work / rel).read_text(encoding="utf-8", errors="replace").splitlines(keepends=True) if rel in now else []
        d = "".join(difflib.unified_diff(old, new, f"a/{rel}", f"b/{rel}", n=2))
        changed.append(
            {
                "path": rel,
                "op": "add" if rel not in base else "delete" if rel not in now else "edit",
                "plus": sum(1 for x in d.splitlines() if x.startswith("+") and not x.startswith("+++")),
                "minus": sum(1 for x in d.splitlines() if x.startswith("-") and not x.startswith("---")),
            }
        )
        (DIR / p["id"] / "changes.diff").open("a", encoding="utf-8").write(d)
    p["changed"] = changed
    _save(p)
    return changed


def _npm_build(web: Path, log: list) -> str:
    npm = shutil.which("npm") or "npm"
    try:
        r = subprocess.run(
            [npm, "run", "build"],
            cwd=web,
            capture_output=True,
            text=True,
            timeout=600,
            shell=os.name == "nt",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as e:
        log.append(f"build: {e}"[:300])
        return "failed"
    if r.returncode:
        log.append(("build failed: " + (r.stdout + r.stderr)[-600:]).strip())
        return "failed"
    return "ok"


def _decision(p):
    from . import alerts, decisions
    from .config import load

    base = alerts.public_url(load())
    files = ", ".join(f"{c['path']} (+{c['plus']}/-{c['minus']})" for c in p["changed"][:8])
    prev = (
        f"\nPreview: <{base}/preview/{p['id']}/>"
        if base and p.get("preview_build") == "ok"
        else (
            "\nThe page didn't build in the copy, so applying it would break the page."
            if p.get("preview_build") == "failed"
            else ""
        )
    )
    decisions.create(
        "selfedit",
        p["id"],
        f"Dashboard change: {p['request'][:80]}",
        f"{(p.get('summary') or '').strip()[:600]}\nFiles: {files}{prev}",
        [
            {"id": "apply", "label": "Apply", "action": "selfedit", "style": "acc"},
            {"id": "reject", "label": "Reject", "action": "selfedit"},
        ],
        ctx={"proposal": p["id"]},
        link=f"preview/{p['id']}/",
    )


def _tell(p, title, msg):
    from . import alerts

    alerts.push(
        {"kind": "decision", "key": f"selfedit|{p['id']}|{p['status']}", "title": title, "message": msg}, quiet_ok=True
    )


def diff_text(pid: str) -> str:
    f = DIR / pid / "changes.diff"
    return f.read_text(encoding="utf-8") if f.exists() else ""


def apply(pid: str) -> str:
    p = get(pid)
    if p["status"] != "ready":
        raise ValueError(f"proposal is {p['status']}")
    work = DIR / pid / "repo"
    live = _files(ROOT)
    clash = [c["path"] for c in p["changed"] if live.get(c["path"]) != p["base"].get(c["path"])]
    if clash:
        raise ValueError(
            "these files changed since the copy was made, so it won't overwrite them: " + ", ".join(clash[:5])
        )
    for c in p["changed"]:
        dst = ROOT / c["path"]
        if c["op"] == "delete":
            dst.unlink(missing_ok=True)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(work / c["path"], dst)
    p.update(status="applied", applied=datetime.now().isoformat(timespec="seconds"))
    _save(p)
    msg = f"Applied {len(p['changed'])} file(s)."
    if any(c["path"].startswith("web-next/") for c in p["changed"]):
        r = _npm_build(ROOT / "web-next", p["log"])
        msg += " Page rebuilt: reload it." if r == "ok" else " The page build FAILED: check web-next."
    if any(c["path"].endswith(".py") for c in p["changed"]):
        msg += " Server restarting (back in ~30s)."
        threading.Timer(3, lambda: os._exit(3)).start()  # the watchdog starts it again with the new code
    _cleanup(pid, keep_meta=True)
    return msg


def reject(pid: str) -> str:
    p = get(pid)
    p.update(status="rejected")
    _save(p)
    _cleanup(pid, keep_meta=True)
    return "Rejected and deleted the copy."


def _cleanup(pid: str, keep_meta=True):
    work = DIR / pid / "repo"
    nm = work / "web-next" / "node_modules"
    if nm.exists():
        try:
            os.rmdir(nm)  # removes the junction only, never the real node_modules
        except OSError:
            return  # don't risk rmtree following a junction
    shutil.rmtree(work, ignore_errors=True)
