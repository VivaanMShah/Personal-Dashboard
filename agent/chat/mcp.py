"""Tiny MCP client (stdio, JSON-RPC 2.0, newline-delimited). No SDK, so you can read it.

    c = MCPClient(["uvx", "windows-mcp", "serve"]); c.start()
    c.list_tools()                 -> [{"name", "description", "inputSchema"}, ...]
    c.call_tool("Click-Tool", {...}) -> text
"""
import itertools
import json
import queue
import subprocess
import threading


class MCPError(RuntimeError):
    pass


class MCPClient:
    def __init__(self, cmd: list[str], timeout: float = 60):
        self.cmd = cmd
        self.timeout = timeout
        self.proc = None
        self._ids = itertools.count(1)
        self._waiting: dict[int, queue.Queue] = {}
        self._lock = threading.Lock()

    # ---- lifecycle ----
    def start(self):
        if self.alive():
            return self
        self.proc = subprocess.Popen(
            self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        threading.Thread(target=self._reader, daemon=True).start()
        self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "dashboard-chat", "version": "1"}}, timeout=180)
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return self

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def close(self):
        if self.alive():
            self.proc.kill()

    # ---- protocol ----
    def _send(self, msg):
        with self._lock:
            self.proc.stdin.write(json.dumps(msg) + "\n")
            self.proc.stdin.flush()

    def _reader(self):
        for line in self.proc.stdout:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            q = self._waiting.pop(msg.get("id"), None) if "id" in msg else None
            if q:
                q.put(msg)
        for q in list(self._waiting.values()):  # process died
            q.put({"error": {"message": "MCP server exited"}})

    def request(self, method, params=None, timeout=None):
        if not self.alive():
            raise MCPError("MCP server not running")
        rid = next(self._ids)
        q: queue.Queue = queue.Queue()
        self._waiting[rid] = q
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})
        try:
            msg = q.get(timeout=timeout or self.timeout)
        except queue.Empty:
            self._waiting.pop(rid, None)
            raise MCPError(f"{method} timed out")
        if "error" in msg:
            raise MCPError(msg["error"].get("message", str(msg["error"])))
        return msg.get("result", {})

    def list_tools(self):
        return self.request("tools/list").get("tools", [])

    def call_tool(self, name, args) -> str:
        res = self.request("tools/call", {"name": name, "arguments": args or {}})
        parts = []
        for c in res.get("content", []):
            if c.get("type") == "text":
                parts.append(c["text"])
            else:
                parts.append(f"[{c.get('type')} omitted]")  # local model is text-only
        text = "\n".join(parts)
        if res.get("isError"):
            raise MCPError(text or "tool error")
        return text
