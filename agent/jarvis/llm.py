"""OpenAI-style chat client for Strata / llama-server, with tool calling and streaming.

`chat()` yields ("text", delta) while streaming, then returns the full assistant message
({"role": "assistant", "content": ..., "tool_calls": [...]}) via StopIteration.value.
Use `complete()` if you just want the final message.
"""
import json

import requests


class LLMError(RuntimeError):
    pass


class StrataLLM:
    def __init__(self, url: str, model: str | None = None, timeout: int = 300, api_key: str | None = None):
        if not url:
            raise LLMError("Set [strata] url in config.toml (e.g. http://127.0.0.1:8080)")
        self.url = url.rstrip("/")
        self.model = model
        self.timeout = timeout
        if api_key is None:
            from ..config import load
            api_key = load().get("strata", {}).get("api_key", "")
        self.headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    def models(self):
        r = requests.get(f"{self.url}/v1/models", timeout=10, headers=self.headers)
        r.raise_for_status()
        return [m["id"] for m in r.json().get("data", [])]

    def chat(self, messages, tools=None, cancel=None):
        body = {"messages": messages, "stream": True, "temperature": 0.3}
        if self.model:
            body["model"] = self.model
        if tools:
            body["tools"] = tools
        try:
            r = requests.post(f"{self.url}/v1/chat/completions", json=body, stream=True, headers=self.headers,
                              timeout=(10, self.timeout))
            r.raise_for_status()
        except requests.RequestException as e:
            raise LLMError(f"Strata not reachable at {self.url}: {e}") from e

        content, calls = [], {}
        try:
            for raw in r.iter_lines(decode_unicode=True):
                if cancel is not None and cancel.is_set():
                    break
                if not raw or not raw.startswith("data:"):
                    continue
                data = raw[5:].strip()
                if data == "[DONE]":
                    break
                delta = (json.loads(data).get("choices") or [{}])[0].get("delta", {})
                if delta.get("content"):
                    content.append(delta["content"])
                    yield ("text", delta["content"])
                for tc in delta.get("tool_calls") or []:
                    c = calls.setdefault(tc.get("index", 0), {"id": "", "name": "", "args": ""})
                    c["id"] = tc.get("id") or c["id"]
                    fn = tc.get("function") or {}
                    c["name"] += fn.get("name") or ""
                    c["args"] += fn.get("arguments") or ""
        finally:
            r.close()

        msg = {"role": "assistant", "content": "".join(content) or None}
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
