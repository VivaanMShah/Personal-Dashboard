"""Everything that talks to a language model.

The dashboard runs on your local model (Basalt or any OpenAI-style server). find() works out which local server is
up, pick() falls back to the cloud model in [cloud] when you switched one on, LocalLLM is the streaming chat client,
and small() is the single door for the little background jobs (brief, ideas, email check, ask box, breaking-news
scoring). With no model at all those jobs are skipped, unless [ai] claude_fallback is on, in which case they go to
`claude -p`. Also here: starting and stopping the model from the page, and a short summary of its
speed and GPU use for the Chat tab.
"""

import ctypes
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import requests
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .config import DATA, ROOT, load

# --- Finding the local model ---
PORTS = [8099, 8080, 8081, 8082, 8083, 8000, 8001, 5000, 5001, 1234]
_cache = {"at": 0.0, "val": None, "key": None}


def _models(url, key=None, timeout=1.5):
    """[(id, owned_by)] of loaded models, or None if nothing answers there."""
    try:
        r = requests.get(
            f"{url.rstrip('/')}/v1/models", timeout=timeout, headers={"Authorization": f"Bearer {key}"} if key else {}
        )
        if not r.ok:
            return None
        out = []
        for m in r.json().get("data", []):
            state = (m.get("status") or {}).get("value", "loaded")
            if state in ("loaded", "ready", None):
                out.append((m.get("id"), m.get("owned_by", "")))
        return out
    except Exception:
        return None


def find(cfg, fresh=False):
    """{"kind": "basalt"|"llamacpp"|"strata", "url", "api_key", "model", "label"} or None."""
    lc, st, ba = cfg.get("llamacpp", {}), cfg.get("strata", {}), cfg.get("basalt", {})
    key = (ba.get("url"), lc.get("url"), lc.get("api_key"), st.get("url"), st.get("api_key"))
    if not fresh and _cache["key"] == key and time.time() - _cache["at"] < 30:
        return _cache["val"]
    val = None
    if ba.get("url"):
        ms = _models(ba["url"], ba.get("api_key"))
        if ms:
            val = {
                "kind": "basalt",
                "url": ba["url"],
                "api_key": ba.get("api_key", ""),
                "model": ms[0][0],
                "label": ms[0][0],
            }
    if not val and lc.get("url"):
        ms = _models(lc["url"], lc.get("api_key"))
        if ms:
            val = {
                "kind": "llamacpp",
                "url": lc["url"],
                "api_key": lc.get("api_key", ""),
                "model": lc.get("model") or None,
                "label": ms[0][0],
            }
    if not val and lc and lc.get("autodetect", True):
        # all ports at once: Windows takes ~2s to refuse a closed localhost port, so one by one is slow
        from concurrent.futures import ThreadPoolExecutor

        skip = {(st.get("url") or "").rstrip("/"), (ba.get("url") or "").rstrip("/")}
        urls = [u for u in (f"http://127.0.0.1:{p}" for p in PORTS) if u not in skip]
        with ThreadPoolExecutor(max_workers=max(1, len(urls))) as ex:
            found = list(ex.map(lambda u: _models(u, lc.get("api_key"), timeout=0.8), urls))
        for url, ms in zip(urls, found):  # first in PORTS order wins
            if ms and any(o in ("llamacpp", "basalt") for _, o in ms):
                kind = "basalt" if any(o == "basalt" for _, o in ms) else "llamacpp"
                val = {"kind": kind, "url": url, "api_key": lc.get("api_key", ""), "model": None, "label": ms[0][0]}
                break
    if not val and st.get("url"):
        ms = _models(st["url"], st.get("api_key"), timeout=3)
        if ms:
            val = {
                "kind": "strata",
                "url": st["url"],
                "api_key": st.get("api_key", ""),
                "model": st.get("model") or None,
                "label": ms[0][0],
            }
    _cache.update(at=time.time(), val=val, key=key)
    return val


def cloud(cfg):
    """The cloud model from [cloud], when it's switched on and filled in. Not probed: a bad key shows up as an error."""
    c = cfg.get("cloud", {})
    if not (c.get("enabled") and c.get("url") and c.get("model")):
        return None
    return {"kind": "cloud", "url": c["url"], "api_key": c.get("api_key", ""), "model": c["model"], "label": c["model"]}


def pick(cfg):
    """The model to use right now: your local one if it's up, else the cloud one if you switched it on."""
    return find(cfg) or cloud(cfg)


def client(cfg, timeout=300):
    """A ready LocalLLM client for the model pick() chooses, or None when there's none."""
    f = pick(cfg)
    if not f:
        return None
    temp = None if f["kind"] == "cloud" else 0.3
    return LocalLLM(f["url"], f["model"], timeout=timeout, api_key=f["api_key"], temperature=temp)


# --- Chat client ---
class LLMError(RuntimeError):
    pass


def _friendly(r) -> str:
    """Turn a model server error response into something worth showing."""
    try:
        msg = r.json().get("error") or {}
        msg = msg.get("message") if isinstance(msg, dict) else msg
    except Exception:
        msg = r.text[:200]
    if r.status_code == 409 or "no model" in str(msg).lower():
        return "No model is loaded. Press Start model in the Chat tab (or load one in Basalt), then try again."
    if r.status_code in (401, 403):
        return "The local model server rejected the API key. Check api_key under [basalt] in config.toml."
    return f"Local model error {r.status_code}: {msg}"


class _ThinkSplitter:
    """Routes <think>...</think> text to 'think' and everything else to 'text', across chunk boundaries."""

    OPEN, CLOSE = "<think>", "</think>"

    def __init__(self):
        self.buf, self.inside = "", False

    def feed(self, s):
        self.buf += s
        out = []
        while self.buf:
            tag = self.CLOSE if self.inside else self.OPEN
            i = self.buf.find(tag)
            if i >= 0:
                if i:
                    out.append(("think" if self.inside else "text", self.buf[:i]))
                self.buf, self.inside = self.buf[i + len(tag) :], not self.inside
                continue
            # keep a possible partial tag at the end for the next chunk
            keep = next((k for k in range(min(len(tag) - 1, len(self.buf)), 0, -1) if tag.startswith(self.buf[-k:])), 0)
            emit, self.buf = (self.buf[:-keep], self.buf[-keep:]) if keep else (self.buf, "")
            if emit:
                out.append(("think" if self.inside else "text", emit))
            break
        return out

    def flush(self):
        out = [("think" if self.inside else "text", self.buf)] if self.buf else []
        self.buf = ""
        return out


class LocalLLM:
    """Talks to one model server. chat() streams; complete() just returns the final message."""

    def __init__(
        self, url: str, model: str | None = None, timeout: int = 300, api_key: str | None = None, temperature=0.3
    ):
        if not url:
            raise LLMError("Set [basalt] url in config.toml (e.g. http://127.0.0.1:8081)")
        self.url = re.sub(r"/v1/?$", "", url.rstrip("/"))  # accept base url or .../v1
        self.model = model
        self.timeout = timeout
        self.temperature = temperature  # None = the server's default (some cloud models only allow theirs)
        if api_key is None:
            api_key = load().get("strata", {}).get("api_key", "")  # only set in old Strata setups
        self.headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self.last_stats: dict = {}

    def model_info(self) -> list[dict]:
        """Loaded models: [{"id", "label", "n_ctx"}]. Empty list = the server is up but nothing is loaded."""
        r = requests.get(f"{self.url}/v1/models", timeout=10, headers=self.headers)
        if not r.ok:
            raise LLMError(_friendly(r))
        out = []
        for m in r.json().get("data", []):
            meta = m.get("meta") or {}
            state = (m.get("status") or {}).get("value", "loaded")
            if state not in ("loaded", "ready", None):
                continue
            out.append(
                {
                    "id": m["id"],
                    "label": meta.get("label") or m["id"],
                    "n_ctx": meta.get("n_ctx") or m.get("context_length"),
                }
            )
        return out

    def models(self):
        return [m["id"] for m in self.model_info()]

    def chat(self, messages, tools=None, cancel=None):
        body = {"messages": messages, "stream": True, "stream_options": {"include_usage": True}}
        if self.temperature is not None:
            body["temperature"] = self.temperature
        if self.model:
            body["model"] = self.model
        if tools:
            body["tools"] = tools
        t0 = time.time()
        try:
            r = requests.post(
                f"{self.url}/v1/chat/completions",
                json=body,
                stream=True,
                headers=self.headers,
                timeout=(10, self.timeout),
            )
        except requests.RequestException as e:
            raise LLMError(f"The local model isn't reachable at {self.url}. Is it running?") from e
        if not r.ok:
            raise LLMError(_friendly(r))

        # SSE responses often have no charset, and requests then assumes Latin-1, which garbles
        # ’ — é and emoji ("canâ€™t"). The stream is always UTF-8.
        r.encoding = "utf-8"
        content, calls, chars = [], {}, 0
        first, usage, timings, served = None, None, None, None
        split = _ThinkSplitter()
        try:
            for raw in r.iter_lines(decode_unicode=True):
                if cancel is not None and cancel.is_set():
                    break
                if not raw or not raw.startswith("data:"):
                    continue
                data = raw[5:].strip()
                if data == "[DONE]":
                    break
                j = json.loads(data)
                served = j.get("model") or served
                usage = j.get("usage") or usage
                timings = j.get("timings") or timings
                delta = (j.get("choices") or [{}])[0].get("delta", {}) if j.get("choices") else {}
                pieces = []
                if delta.get("reasoning_content"):
                    pieces.append(("think", delta["reasoning_content"]))
                if delta.get("content"):
                    pieces += split.feed(delta["content"])
                for kind, text in pieces:
                    if first is None:
                        first = time.time() - t0
                    chars += len(text)
                    if kind == "text":
                        content.append(text)
                    yield (kind, text)
                for tc in delta.get("tool_calls") or []:
                    if first is None:
                        first = time.time() - t0
                    c = calls.setdefault(tc.get("index", 0), {"id": "", "name": "", "args": ""})
                    c["id"] = tc.get("id") or c["id"]
                    fn = tc.get("function") or {}
                    c["name"] += fn.get("name") or ""
                    c["args"] += fn.get("arguments") or ""
                    chars += len(fn.get("arguments") or "")
            for kind, text in split.flush():
                if kind == "text":
                    content.append(text)
                yield (kind, text)
        finally:
            r.close()

        total = time.time() - t0
        out_tokens = (usage or {}).get("completion_tokens") or (timings or {}).get("predicted_n") or max(1, chars // 4)
        gen_secs = max(0.05, total - (first or 0))
        tps = (timings or {}).get("predicted_per_second") or out_tokens / gen_secs
        self.last_stats = {
            "model": served or self.model,
            "ttft": round(first or total, 2),
            "secs": round(total, 2),
            "tokens": int(out_tokens),
            "prompt_tokens": (usage or {}).get("prompt_tokens") or (timings or {}).get("prompt_n"),
            "tps": round(float(tps), 1),
            "estimated": not (usage or timings),
        }

        msg = {"role": "assistant", "content": "".join(content).strip() or None}
        if calls:
            msg["tool_calls"] = [
                {
                    "id": c["id"] or f"call_{i}",
                    "type": "function",
                    "function": {"name": c["name"], "arguments": c["args"] or "{}"},
                }
                for i, c in sorted(calls.items())
            ]
        return msg

    def complete(self, messages, tools=None):
        gen = self.chat(messages, tools)
        try:
            while True:
                next(gen)
        except StopIteration as s:
            return s.value


# --- Reading replies ---
def json_list(raw):
    """First JSON list in a model reply. Tolerates <think> blocks, ```json fences and prose before/after."""
    raw = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.S)
    dec = json.JSONDecoder()
    for m in re.finditer(r"\[", raw):
        try:
            items, _ = dec.raw_decode(raw, m.start())
        except json.JSONDecodeError:
            continue
        if isinstance(items, list) and any(isinstance(i, dict) for i in items):
            return items
    return []


# --- Claude Code CLI ---
DEFAULT_SYSTEM = "You write a short personal briefing. Plain text, no preamble, no markdown headers."


def find_exe():
    """Path to the claude CLI. Scheduled tasks may not see the user PATH, so also check the usual install spots."""
    exe = shutil.which("claude") or shutil.which("claude.cmd")
    if exe:
        return exe
    for c in (Path.home() / ".local/bin/claude.exe", Path.home() / "AppData/Roaming/npm/claude.cmd"):
        if c.exists():
            return str(c)
    raise RuntimeError("claude CLI not found on PATH")


def _claude_env():
    """Drop session vars inherited from a parent Claude app so the CLI uses its own login."""
    return {
        k: v
        for k, v in os.environ.items()
        if not (k.startswith("CLAUDE_CODE_") or k in ("CLAUDECODE", "ANTHROPIC_BASE_URL", "CLAUDE_PID"))
    }


def run(exe, model, prompt, system=DEFAULT_SYSTEM):
    """One prompt in, plain text out. No tools. Falls back to plain flags if this CLI version lacks one."""
    lean = [exe, "-p", "--model", model, "--output-format", "text", "--system-prompt", system, "--tools", ""]
    plain = [exe, "-p", "--model", model, "--output-format", "text"]
    last_err = ""
    for cmd in (lean, plain):
        r = subprocess.run(
            cmd,
            input=prompt,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=180,
            cwd=str(DATA),
            env=_claude_env(),
        )
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
        last_err = (r.stderr or r.stdout).strip()[:300]
    raise RuntimeError(f"claude failed: {last_err}")


# --- Small jobs ---
class LocalOff(RuntimeError):
    """No model is available (local off, no cloud model, Claude fallback off)."""


def small(prompt, cfg, system=None, timeout=180):
    """(text, label). label is who wrote it, e.g. "Qwen4-35B-A3B" or "Claude Haiku"."""
    found = pick(cfg)
    if found:
        llm = client(cfg, timeout=timeout)
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        try:
            text = (llm.complete(msgs).get("content") or "").strip()
            if text:
                return text, found["label"]
        except Exception as e:
            if not fallback(cfg):
                raise LocalOff(f"local model failed: {str(e)[:120]}")
    if not fallback(cfg):
        raise LocalOff("local model is off")
    model = cfg.get("brief", {}).get("model", "haiku")
    text = run(find_exe(), model, prompt, system=system or DEFAULT_SYSTEM)
    return text, f"Claude {model.title()}"


def fallback(cfg) -> bool:
    """True when [ai] claude_fallback lets a job go to Claude while the local model is off."""
    return bool(cfg.get("ai", {}).get("claude_fallback", False))


# --- Starting and stopping the model ---
PID = ROOT / "data" / "llama.pid"  # file names predate Basalt; kept so a running model is still found
LOG = ROOT / "data" / "llama.log"
ENGINES = ("basalt", "llamacpp")


def _alive(pid: int) -> bool:
    # os.kill(pid, 0) would terminate the process on Windows, so ask the kernel instead
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    ok = k.GetExitCodeProcess(h, ctypes.byref(code))
    k.CloseHandle(h)
    return bool(ok) and code.value == 259  # STILL_ACTIVE


def _pid():
    try:
        p = int(PID.read_text().strip().split(":")[-1])
        return p if _alive(p) else None
    except Exception:
        return None


def _tail(n=1):
    try:
        lines = [l.strip() for l in LOG.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()]
        return lines[-n:]
    except Exception:
        return []


def engine(cfg):
    """(section name, its config) of the engine the Start button runs, or (None, {})."""
    for name in ENGINES:
        sec = cfg.get(name, {})
        if (sec.get("start_cmd") or "").strip():
            return name, sec
    return None, {}


def _load_pct(cfg):
    """Basalt reports how far a model load is; llama.cpp doesn't."""
    url = cfg.get("basalt", {}).get("url")
    if not url:
        return None
    try:
        return requests.get(f"{url.rstrip('/')}/health", timeout=1).json().get("percent")
    except Exception:
        return None


def status(cfg):
    name, _ = engine(cfg)
    pid = _pid()
    found = find(cfg, fresh=True)
    if found:
        state = "ready"
    elif pid:
        state = "loading"
    elif PID.exists() and _tail():
        state = "crashed"
    else:
        state = "stopped"
    return {
        "state": state,
        "can_start": bool(name),
        "starts": name,
        "ours": bool(pid),
        "pid": pid,
        "engine": found and found["kind"],
        "model": found and found["label"],
        "percent": _load_pct(cfg) if state == "loading" else None,
        "log": _tail(1)[0][:200] if state in ("loading", "crashed") and _tail() else "",
    }


def _model_env():
    """The dashboard runs inside its own .venv; a launched server (Basalt runs Python) must see your normal Python."""
    env = dict(os.environ)
    venv = env.pop("VIRTUAL_ENV", None)
    env.pop("PYTHONHOME", None)
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONUSERBASE", None)  # set by the Store Python the .venv is built on; hides your user packages
    root = str(ROOT).lower()
    parts = [
        x
        for x in env.get("PATH", "").split(os.pathsep)
        if x and not x.lower().startswith(root) and not (venv and x.lower().startswith(venv.lower()))
    ]
    env["PATH"] = os.pathsep.join(parts)
    return env


def start(cfg):
    name, sec = engine(cfg)
    if not name:
        raise ValueError("Set start_cmd under [basalt] or [llamacpp] in config.toml first")
    if _pid() or find(cfg, fresh=True):
        return status(cfg)
    cmd = sec["start_cmd"].strip()
    exe = cmd.split('"')[1] if cmd.startswith('"') else cmd.split()[0]
    cwd = sec.get("start_cwd") or (str(Path(exe).parent) if Path(exe).parent.exists() else None)
    log = open(LOG, "w", encoding="utf-8")
    flags = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    try:  # break out of the scheduler's job so restarting the dashboard doesn't kill the model
        p = subprocess.Popen(
            cmd,
            cwd=cwd,
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            env=_model_env(),
            creationflags=flags | 0x01000000,
        )  # CREATE_BREAKAWAY_FROM_JOB
    except OSError:
        p = subprocess.Popen(
            cmd,
            cwd=cwd,
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            env=_model_env(),
            creationflags=flags,
        )
    PID.write_text(f"{name}:{p.pid}")
    _cache["at"] = 0
    return {**status(cfg), "state": "loading"}


def stop(cfg):
    pid = _pid()
    if pid:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    PID.unlink(missing_ok=True)
    _cache["at"] = 0
    return status(cfg)


# --- Speed and GPU stats ---
def get_json(url, path, key, timeout=2):
    """GET url+path as JSON, or None if it fails."""
    try:
        r = requests.get(
            f"{url.rstrip('/')}{path}", timeout=timeout, headers={"Authorization": f"Bearer {key}"} if key else {}
        )
        return r.json() if r.ok else None
    except Exception:
        return None


def num(v, d=1):
    """Round a number for display; None for anything else."""
    return round(v, d) if isinstance(v, (int, float)) else None


def basalt_stats(url, key):
    """None when Basalt isn't answering; a small loading dict while it starts."""
    m = get_json(url, "/metrics", key)
    st = get_json(url, "/v1/status", key) or {}
    if m is None:
        h = get_json(url, "/health", key, timeout=1)
        if h:  # up but still registering / loading
            return {"engine": "basalt", "state": "loading", "load_pct": h.get("percent"), "model": h.get("model")}
        return None
    live, eng, tot = m.get("live") or {}, m.get("engine") or {}, m.get("totals") or {}
    reqs = [r for r in (m.get("requests") or []) if r.get("decode_tok_s")]
    last = (m.get("requests") or [None])[0] or {}
    read = (last.get("prompt_tokens") or 0) - (last.get("reused") or 0)
    machine = st.get("machine") or {}
    gpu, ram = machine.get("gpu") or {}, machine.get("ram") or {}
    prompt, reused = tot.get("prompt") or 0, tot.get("reused") or 0
    return {
        "engine": "basalt",
        "model": eng.get("model") or st.get("model"),
        "state": live.get("state") or "idle",
        "phase": live.get("phase"),
        "load_pct": (live.get("load") or {}).get("percent") if live.get("load") else None,
        "max_context": eng.get("max_context") or (st.get("context") or {}).get("native"),
        "live": {
            "tok_s": live.get("tok_s"),
            "generated": live.get("generated"),
            "prompt_tokens": live.get("prompt_tokens"),
            "elapsed_s": live.get("elapsed_s"),
            "queued": live.get("queued"),
        },
        "last": {
            "decode_tok_s": last.get("decode_tok_s"),
            "ttft_s": last.get("ttft_s"),
            "prefill_tok_s": num(read / (last["prompt_ms"] / 1000)) if last.get("prompt_ms") and read > 0 else None,
            "output_tokens": last.get("output_tokens"),
            "prompt_tokens": last.get("prompt_tokens"),
            "reused": last.get("reused"),
            "draft_accept": num(100 * last["drafts_accepted"] / last["drafts_offered"], 0)
            if last.get("drafts_offered")
            else None,
        }
        if last
        else None,
        "recent": [r["decode_tok_s"] for r in reqs[:24]][::-1],
        "best": (m.get("best") or {}).get("decode", {}).get("tok_s"),
        "totals": {
            "requests": tot.get("requests"),
            "prompt": prompt,
            "output": tot.get("written"),
            "cache_hit_pct": num(100 * reused / prompt, 0) if prompt else None,
            "since": tot.get("since"),
        },
        "gpu": {
            "name": gpu.get("name"),
            "used_mib": gpu.get("used_mib"),
            "total_mib": gpu.get("total_mib"),
            "util": gpu.get("util_pct"),
            "temp": gpu.get("temp_c"),
            "power": gpu.get("power_w"),
        }
        if gpu
        else None,
        "ram": ram or None,
        "uptime_s": st.get("uptime_s"),
    }


# --- Routes ---
router = APIRouter()


@router.get("/api/llm")
def llm_status():
    """Your local model server: stopped / loading / ready / crashed, and whether Start is set up."""
    return status(load())


@router.post("/api/llm/start")
def llm_start():
    try:
        return start(load())
    except (ValueError, OSError) as e:
        raise HTTPException(400, str(e))


@router.post("/api/llm/stop")
def llm_stop():
    return stop(load())


@router.get("/api/model/stats")
def stats():
    cfg = load()
    ba = cfg.get("basalt", {})
    if ba.get("url"):
        s = basalt_stats(ba["url"], ba.get("api_key"))
        if s:
            return s
    f = find(cfg)
    if not f:
        return {"engine": None, "state": "off"}
    props = get_json(f["url"], "/props", f["api_key"]) or {}
    n_ctx = (props.get("default_generation_settings") or {}).get("n_ctx")
    return {"engine": f["kind"], "model": f["label"], "state": "idle", "max_context": n_ctx}


class ModelChatIn(BaseModel):
    messages: list
    temperature: float = 1.0


@router.post("/api/model/chat")
def model_chat(body: ModelChatIn):
    """Streams a reply as simple events: {"think"}, {"text"}, then {"done", usage, speed}."""
    cfg = load()
    f = find(cfg, fresh=True)
    if not f:
        raise HTTPException(503, "No local model is running. Press Start model.")
    payload = {
        "model": f["model"] or f["label"],
        "messages": body.messages,
        "stream": True,
        "stream_options": {"include_usage": True},
        "temperature": body.temperature,
        "top_p": 0.95,
    }
    headers = {"Authorization": f"Bearer {f['api_key']}"} if f["api_key"] else {}

    def ev(o):
        return f"data: {json.dumps(o)}\n\n"

    def gen():
        start, first, n, usage, timings = time.time(), None, 0, None, None
        try:
            with requests.post(
                f"{f['url'].rstrip('/')}/v1/chat/completions",
                json=payload,
                headers=headers,
                stream=True,
                timeout=(5, 600),
            ) as r:
                if not r.ok:
                    yield ev({"error": f"{r.status_code}: {r.text[:300]}"})
                    return
                for raw in r.iter_lines():  # bytes: SSE has no charset header, so requests would guess Latin-1
                    line = raw.decode("utf-8", "replace") if raw else ""
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        j = json.loads(data)
                    except ValueError:
                        continue
                    usage = j.get("usage") or usage
                    timings = j.get("timings") or timings
                    for c in j.get("choices") or []:
                        d = c.get("delta") or {}
                        for k, out in (("reasoning_content", "think"), ("content", "text")):
                            if d.get(k):
                                first = first or time.time()
                                n += 1
                                yield ev({out: d[k]})
        except requests.RequestException as e:
            yield ev({"error": f"Lost the model: {e}"[:300]})
            return
        end = time.time()
        out_tokens = (usage or {}).get("completion_tokens") or n
        tok_s = (timings or {}).get("predicted_per_second") or (
            out_tokens / (end - first) if first and end > first else None
        )
        yield ev(
            {
                "done": True,
                "usage": usage,
                "engine": f["kind"],
                "model": f["label"],
                "ttft_s": num(first - start, 2) if first else None,
                "tok_s": num(tok_s),
                "tokens": out_tokens,
                "seconds": num(end - start),
            }
        )

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


class ProxyChatIn(BaseModel):
    messages: list[dict]


@router.post("/api/strata/chat")
def proxy_chat(c: ProxyChatIn):
    """One-shot (non-streaming) reply from the local model. The path is from the Strata days; kept for scripts."""
    found = find(load())
    if not found:
        raise HTTPException(503, "No local model is running")
    url = re.sub(r"/v1/?$", "", found["url"].rstrip("/"))
    try:
        r = requests.post(
            f"{url}/v1/chat/completions",
            json={"messages": c.messages, "stream": False},
            timeout=300,
            headers={"Authorization": f"Bearer {found['api_key']}"} if found["api_key"] else {},
        )
        r.raise_for_status()
        return {"reply": r.json()["choices"][0]["message"]["content"]}
    except Exception as e:
        raise HTTPException(502, f"Local model error: {e}")
