"""A small Agent Client Protocol (ACP) client: runs `hermes acp` / `opencode acp` and talks JSON-RPC over stdio.

One ACPClient = one agent process. request() blocks for the reply; notifications (session/update) go to
on_notify; requests from the agent (session/request_permission, fs/*, terminal/*) go to on_request, each on
its own thread so a permission prompt waiting for you doesn't stall the reader.
"""
import collections
import json
import os
import subprocess
import threading



def kill_tree(p):
    """Kill a process and everything it started."""
    if p.poll() is None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        else:
            p.kill()


class ACPError(Exception):
    pass


class ACPClient:
    def __init__(self, cmd: list[str], env: dict | None = None, cwd: str | None = None,
                 on_notify=None, on_request=None):
        self.cmd, self.env, self.cwd = cmd, env, cwd
        self.on_notify = on_notify or (lambda method, params: None)
        self.on_request = on_request  # (method, params) -> result dict; raise to answer with an error
        self.proc: subprocess.Popen | None = None
        self._next = 0
        self._waiting: dict[int, list] = {}  # id -> [Event, reply]
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self.stderr = collections.deque(maxlen=40)  # last lines, for error messages

    # ---- lifecycle ----
    def start(self):
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self.proc = subprocess.Popen(self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     cwd=self.cwd, env={**os.environ, **(self.env or {})}, creationflags=flags)
        threading.Thread(target=self._read, daemon=True, name="acp-read").start()
        threading.Thread(target=self._drain, daemon=True, name="acp-err").start()
        return self

    @property
    def alive(self) -> bool:
        return bool(self.proc and self.proc.poll() is None)

    def close(self):
        if self.alive:
            kill_tree(self.proc)
        with self._lock:
            for slot in self._waiting.values():
                slot[1] = {"error": {"message": "agent closed"}}
                slot[0].set()

    # ---- JSON-RPC ----
    def _send(self, msg: dict):
        if not self.alive:
            raise ACPError("the agent process isn't running" + self._tail())
        data = (json.dumps(msg) + "\n").encode("utf-8")
        with self._write_lock:
            self.proc.stdin.write(data)
            self.proc.stdin.flush()

    def request(self, method: str, params: dict, timeout: float | None = 120) -> dict:
        with self._lock:
            self._next += 1
            mid = self._next
            slot = self._waiting[mid] = [threading.Event(), None]
        try:
            self._send({"jsonrpc": "2.0", "id": mid, "method": method, "params": params})
            if not slot[0].wait(timeout):
                raise ACPError(f"{method}: no answer after {timeout:.0f}s")
        finally:
            with self._lock:
                self._waiting.pop(mid, None)
        reply = slot[1] or {}
        if "error" in reply:
            err = reply["error"] or {}
            raise ACPError(f"{method}: {err.get('message') or err}" + (self._tail() if not self.alive else ""))
        return reply.get("result") or {}

    def notify(self, method: str, params: dict):
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def _tail(self) -> str:
        last = [l for l in self.stderr if l.strip()][-3:]
        return (" (" + " | ".join(last)[-300:] + ")") if last else ""

    def _read(self):
        for raw in self.proc.stdout:
            try:
                msg = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue  # agents sometimes print banners on stdout
            if not isinstance(msg, dict):
                continue
            method, mid = msg.get("method"), msg.get("id")
            if method is None and mid is not None:
                with self._lock:
                    slot = self._waiting.get(mid)
                if slot:
                    slot[1] = msg
                    slot[0].set()
            elif method and mid is not None:
                threading.Thread(target=self._answer, args=(mid, method, msg.get("params") or {}), daemon=True).start()
            elif method:
                try:
                    self.on_notify(method, msg.get("params") or {})
                except Exception:
                    pass
        self.close()

    def _answer(self, mid, method, params):
        try:
            if not self.on_request:
                raise ACPError(f"{method} is not supported")
            reply = {"jsonrpc": "2.0", "id": mid, "result": self.on_request(method, params)}
        except Exception as e:
            reply = {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": str(e)[:200]}}
        try:
            self._send(reply)
        except Exception:
            pass

    def _drain(self):
        for raw in self.proc.stderr:
            self.stderr.append(raw.decode("utf-8", "replace").rstrip())
