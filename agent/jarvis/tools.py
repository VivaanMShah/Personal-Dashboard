"""Tool registry. To add a tool: write a function `fn(args, ctx) -> str` and decorate it with @tool(...).

    tier        "auto" | "ask"            (policy can still escalate a call to "blocked")
    path_args   arg names holding paths   (checked against allowed/blocked folders)
    command_arg arg name holding a shell command (checked against the command blocklist)
    external    True if the result is outside text (email, news, files, web): it taints the turn
"""
import json
import os
import subprocess
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from .policy import ASK, AUTO, expand


@dataclass
class Tool:
    name: str
    description: str
    params: dict
    tier: str
    fn: Callable
    path_args: tuple = ()
    command_arg: str | None = None
    external: bool = False
    guard_when_tainted: bool = False  # auto normally, ask after the turn read outside text

    def schema(self):
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": self.params,
                           "required": [k for k, v in self.params.items() if not v.get("optional")]}}}


@dataclass
class Ctx:
    """What a tool gets besides its args."""
    cfg: dict
    cancel: threading.Event = field(default_factory=threading.Event)
    procs: list = field(default_factory=list)  # running subprocesses, killed on Stop


REGISTRY: dict[str, Tool] = {}


def tool(name, description, params=None, tier=AUTO, path_args=(), command_arg=None, external=False,
         guard_when_tainted=False):
    def wrap(fn):
        REGISTRY[name] = Tool(name, description, params or {}, tier, fn, tuple(path_args), command_arg, external,
                              guard_when_tainted)
        return fn
    return wrap


def S(desc, optional=False, type_="string"):
    d = {"type": type_, "description": desc}
    if optional:
        d["optional"] = True
    return d


def run_proc(cmd: list, ctx: Ctx, timeout: int, input_text=None) -> str:
    """Run a subprocess that Stop can kill. No console, no stdin prompts."""
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace",
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    ctx.procs.append(p)
    try:
        out_holder = {}
        t = threading.Thread(target=lambda: out_holder.setdefault("out", p.communicate(input_text)[0]), daemon=True)
        t.start()
        waited = 0.0
        while t.is_alive():
            t.join(0.2)
            waited += 0.2
            if ctx.cancel.is_set():
                kill_tree(p)
                return "[stopped by user]"
            if waited >= timeout:
                kill_tree(p)
                return f"[timed out after {timeout}s]\n" + (out_holder.get("out") or "")
        return (out_holder.get("out") or "").strip() + f"\n[exit {p.returncode}]"
    finally:
        if p in ctx.procs:
            ctx.procs.remove(p)


def kill_tree(p):
    if p.poll() is None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        else:
            p.kill()


def _ps(script, ctx, timeout=15):
    return run_proc(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], ctx, timeout)


# ---------------- dashboard ----------------
def _snap():
    from ..server import snapshot
    return snapshot()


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


@tool("add_task", "Add a task to Vivaan's own list.",
      {"title": S("task title"), "due": S("due as YYYY-MM-DDTHH:MM", optional=True)}, tier=ASK)
def add_task(args, ctx):
    from .. import store
    return f"added task #{store.add_task(args['title'], args.get('due'))}"


@tool("complete_task", "Mark one of Vivaan's own tasks done by id.", {"id": S("task id", type_="integer")}, tier=ASK)
def complete_task(args, ctx):
    from .. import store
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


# ---------------- files ----------------
@tool("list_dir", "List a folder (allowed folders only).", {"path": S("folder path")}, path_args=("path",))
def list_dir(args, ctx):
    p = expand(args["path"])
    items = sorted(p.iterdir(), key=lambda x: (x.is_file(), x.name.lower()))[:200]
    return "\n".join(f"{'f' if i.is_file() else 'd'} {i.name}" + (f"  {i.stat().st_size}b" if i.is_file() else "")
                     for i in items) or "(empty)"


@tool("read_file", "Read a text file (allowed folders only).", {"path": S("file path")},
      path_args=("path",), external=True)
def read_file(args, ctx):
    return expand(args["path"]).read_text(encoding="utf-8", errors="replace")


@tool("write_file", "Write a text file (allowed folders only). Overwrites.",
      {"path": S("file path"), "content": S("file content")}, tier=ASK, path_args=("path",))
def write_file(args, ctx):
    p = expand(args["path"])
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(args["content"], encoding="utf-8")
    return f"wrote {len(args['content'])} chars to {p}"


# ---------------- PC ----------------
@tool("run_powershell", "Run a PowerShell command on the PC (30s timeout, no prompts). Returns output.",
      {"command": S("PowerShell command")}, tier=ASK, command_arg="command", external=True)
def run_powershell(args, ctx):
    timeout = ctx.cfg.get("jarvis", {}).get("powershell_timeout", 30)
    return run_proc(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                     "-Command", args["command"]], ctx, timeout)


@tool("open_app", "Open an app by name or path (e.g. notepad, spotify, code).", {"name": S("app name or path")},
      tier=ASK, command_arg="name")
def open_app(args, ctx):
    return _ps(f"Start-Process -FilePath {json.dumps(args['name'])}", ctx)


@tool("open_url", "Open an http(s) URL in the default browser.", {"url": S("http or https URL")}, tier=ASK)
def open_url(args, ctx):
    u = args["url"]
    if not u.lower().startswith(("http://", "https://")):
        raise ValueError("only http(s) URLs")
    os.startfile(u)
    return f"opened {u}"


@tool("get_clipboard", "Read the clipboard text.", external=True)
def get_clipboard(args, ctx):
    return _ps("Get-Clipboard -Raw", ctx)


@tool("set_clipboard", "Put text on the clipboard.", {"text": S("text")}, tier=ASK)
def set_clipboard(args, ctx):
    run_proc(["powershell", "-NoProfile", "-NonInteractive", "-Command", "$input | Set-Clipboard"], ctx, 10,
             input_text=args["text"])
    return "clipboard set"


@tool("notify", "Show a Windows notification.", {"title": S("title"), "message": S("message")})
def notify(args, ctx):
    t, m = (json.dumps(args.get(k, ""))[1:-1].replace("'", "''") for k in ("title", "message"))
    script = (
        "[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]>$null;"
        "$x=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
        f"$n=$x.GetElementsByTagName('text');$n.Item(0).InnerText='{t}';$n.Item(1).InnerText='{m}';"
        "$a='{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe';"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($a).Show([Windows.UI.Notifications.ToastNotification]::new($x))")
    _ps(script, ctx)
    return "notified"


# ---------------- Claude (always approval) ----------------
@tool("escalate_to_claude", "Ask Claude (cloud, costs tokens) for help with something hard. Vivaan sees and approves the exact prompt.",
      {"prompt": S("the full prompt to send to Claude")}, tier=ASK, external=True)
def escalate_to_claude(args, ctx):
    from .. import brief
    model = ctx.cfg.get("jarvis", {}).get("claude_model", "haiku")
    return brief._run_claude(brief._claude_cmd(), model, args["prompt"],
                             system="You are helping a local assistant. Be concise.")


# ---------------- memory ----------------
# remember is auto, but asks once the turn has read outside text (so a web page or email can't plant memories)
@tool("remember", "Save something Vivaan wants remembered. kind=fact for short facts, note for longer text.",
      {"text": S("what to remember"), "kind": S("fact or note", optional=True), "title": S("note title", optional=True)},
      guard_when_tainted=True)
def remember(args, ctx):
    from . import memory
    return memory.remember(args["text"], args.get("kind") or "fact", args.get("title") or "")


@tool("recall", "Search saved facts and notes by keywords.", {"query": S("keywords")})
def recall(args, ctx):
    from . import memory
    return memory.recall(args["query"])


@tool("forget", "Delete a saved fact or note by id.", {"kind": S("fact or note"), "id": S("id", type_="integer")}, tier=ASK)
def forget(args, ctx):
    from . import memory
    return memory.forget(args.get("kind") or "fact", args["id"])
