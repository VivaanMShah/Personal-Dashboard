"""The Tool type, the registry and the @tool decorator, plus helpers for running processes Stop can kill.

To add a tool: write a function `fn(args, ctx) -> str` in one of the topic files and decorate it with
@tool(...). The options are listed in the package docstring (tools/__init__.py).
"""
import os
import subprocess
import threading
from dataclasses import dataclass, field
from typing import Callable

from ..policy import AUTO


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
    """Register fn as a tool the model can call (see the module docstring for the options)."""
    def wrap(fn):
        REGISTRY[name] = Tool(name, description, params or {}, tier, fn, tuple(path_args), command_arg, external,
                              guard_when_tainted)
        return fn
    return wrap


def S(desc, optional=False, type_="string"):
    """One parameter for a tool's JSON schema."""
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
    """Kill a process and everything it started."""
    if p.poll() is None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        else:
            p.kill()


def ps(script, ctx, timeout=15):
    """Run a short PowerShell script."""
    return run_proc(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], ctx, timeout)
