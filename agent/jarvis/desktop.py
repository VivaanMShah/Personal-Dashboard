"""Desktop control: Windows-MCP tools wrapped into the Jarvis registry (operator profile only).

Only tools listed in config [jarvis.desktop] auto/ask are exposed; everything else is dropped.
The MCP server starts on first use and restarts if Stop killed it.
"""
import threading

from .mcp import MCPClient
from .policy import ASK, AUTO
from .tools import Tool

# extra policy hooks per tool: which args hold commands/text to check against the blocklist
COMMAND_ARGS = {"App": ("name", "executable", "args"), "Type": ("text",), "MultiEdit": ("locs",)}
EXTERNAL = {"Snapshot", "WaitFor"}  # screen content is outside text -> taints the turn
DESKTOP_HINT = ("Desktop control: call Snapshot (use_ui_tree=true, use_vision=false) to see the screen and get "
                "element labels, then Click/Type by label. Re-check with Snapshot after actions.")

_client: MCPClient | None = None
_lock = threading.Lock()


def client(cfg) -> MCPClient:
    global _client
    with _lock:
        if _client is None or not _client.alive():
            cmd = cfg.get("jarvis", {}).get("desktop", {}).get("command", ["uvx", "windows-mcp", "serve"])
            _client = MCPClient(cmd, timeout=120).start()
        return _client


def _params(schema: dict) -> dict:
    props = dict(schema.get("properties") or {})
    req = set(schema.get("required") or [])
    for k, v in props.items():
        v = dict(v)
        v.pop("title", None)
        if k not in req:
            v["optional"] = True
        props[k] = v
    return props


def tools(cfg, mcp_tools=None) -> dict[str, Tool]:
    """Build Tool objects for the allowed Windows-MCP tools. `mcp_tools` lets tests skip the real server."""
    d = cfg.get("jarvis", {}).get("desktop", {})
    tiers = {n: AUTO for n in d.get("auto", [])} | {n: ASK for n in d.get("ask", [])}
    listed = mcp_tools if mcp_tools is not None else client(cfg).list_tools()
    out = {}
    for t in listed:
        name = t["name"]
        if name not in tiers:
            continue

        def fn(args, ctx, _n=name):
            c = client(ctx.cfg)
            ctx.procs.append(c.proc)  # Stop kills the MCP server mid-call; it restarts next time
            try:
                if _n == "Snapshot":
                    args = {"use_vision": False, "use_ui_tree": True, **args}
                return c.call_tool(_n, args)
            finally:
                if c.proc in ctx.procs:
                    ctx.procs.remove(c.proc)

        out[f"desktop_{name.lower()}"] = Tool(
            name=f"desktop_{name.lower()}",
            description=(t.get("description") or "")[:400],
            params=_params(t.get("inputSchema") or {}),
            tier=tiers[name],
            fn=fn,
            command_arg=COMMAND_ARGS.get(name),
            external=name in EXTERNAL,
        )
    return out
