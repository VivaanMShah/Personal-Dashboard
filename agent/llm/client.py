"""OpenAI-style chat client for the local model (Basalt, or any /v1/chat/completions server), with tool calling and streaming.

`chat()` yields ("text", delta) for the answer and ("think", delta) for the model's reasoning
(either a `reasoning_content` field or <think>...</think> inside the text), then returns the
assistant message ({"role": "assistant", "content": ..., "tool_calls": [...]}) via StopIteration.value.
Reasoning is never put in the message, so it doesn't fill up the context on later turns.
After a call, `last_stats` holds speed numbers (tokens/s, time to first token).
Use `complete()` if you just want the final message.
"""
import json
import re
import time

import requests


class LLMError(RuntimeError):
    pass


def _friendly(r) -> str:
    """Turn a model server error response into something worth showing."""
    try:
        msg = (r.json().get("error") or {})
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
                self.buf, self.inside = self.buf[i + len(tag):], not self.inside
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

    def __init__(self, url: str, model: str | None = None, timeout: int = 300, api_key: str | None = None):
        if not url:
            raise LLMError("Set [basalt] url in config.toml (e.g. http://127.0.0.1:8081)")
        self.url = re.sub(r"/v1/?$", "", url.rstrip("/"))  # accept base url or .../v1
        self.model = model
        self.timeout = timeout
        if api_key is None:
            from ..config import load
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
            out.append({"id": m["id"], "label": meta.get("label") or m["id"],
                        "n_ctx": meta.get("n_ctx") or m.get("context_length")})
        return out

    def models(self):
        return [m["id"] for m in self.model_info()]

    def chat(self, messages, tools=None, cancel=None):
        body = {"messages": messages, "stream": True, "temperature": 0.3, "stream_options": {"include_usage": True}}
        if self.model:
            body["model"] = self.model
        if tools:
            body["tools"] = tools
        t0 = time.time()
        try:
            r = requests.post(f"{self.url}/v1/chat/completions", json=body, stream=True, headers=self.headers,
                              timeout=(10, self.timeout))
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
            "ttft": round(first or total, 2), "secs": round(total, 2),
            "tokens": int(out_tokens), "prompt_tokens": (usage or {}).get("prompt_tokens") or (timings or {}).get("prompt_n"),
            "tps": round(float(tps), 1), "estimated": not (usage or timings),
        }

        msg = {"role": "assistant", "content": "".join(content).strip() or None}
        if calls:
            msg["tool_calls"] = [{"id": c["id"] or f"call_{i}", "type": "function",
                                  "function": {"name": c["name"], "arguments": c["args"] or "{}"}}
                                 for i, c in sorted(calls.items())]
        return msg

    def complete(self, messages, tools=None):
        gen = self.chat(messages, tools)
        try:
            while True:
                next(gen)
        except StopIteration as s:
            return s.value
