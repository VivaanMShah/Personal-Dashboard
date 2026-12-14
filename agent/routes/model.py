"""Local model routes for the Chat tab: start/stop the model, see what it's doing, talk to it directly.

GET  /api/llm              stopped / loading / ready / crashed, and whether Start is set up
POST /api/llm/start|stop   run or kill [basalt] start_cmd (see llm/process.py)
GET  /api/model/stats      speed, context, GPU and totals (llm/stats.py)
POST /api/model/chat       streaming chat completion, no tools
POST /api/strata/chat      older one-shot proxy (not used by the page; kept for scripts)
The browser can't call Basalt itself (it refuses requests from other pages), so these proxy it.
"""
import json
import re
import time

import requests
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..config import load
from ..llm import local, process
from ..llm.stats import basalt_stats, get_json, num

router = APIRouter()


@router.get("/api/llm")
def llm_status():
    """Your local model server: stopped / loading / ready / crashed, and whether Start is set up."""
    return process.status(load())


@router.post("/api/llm/start")
def llm_start():
    try:
        return process.start(load())
    except (ValueError, OSError) as e:
        raise HTTPException(400, str(e))


@router.post("/api/llm/stop")
def llm_stop():
    return process.stop(load())


@router.get("/api/model/stats")
def stats():
    cfg = load()
    ba = cfg.get("basalt", {})
    if ba.get("url"):
        s = basalt_stats(ba["url"], ba.get("api_key"))
        if s:
            return s
    f = local.find(cfg)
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
    f = local.find(cfg, fresh=True)
    if not f:
        raise HTTPException(503, "No local model is running. Press Start model.")
    payload = {"model": f["model"] or f["label"], "messages": body.messages, "stream": True,
               "stream_options": {"include_usage": True}, "temperature": body.temperature, "top_p": 0.95}
    headers = {"Authorization": f"Bearer {f['api_key']}"} if f["api_key"] else {}

    def ev(o):
        return f"data: {json.dumps(o)}\n\n"

    def gen():
        start, first, n, usage, timings = time.time(), None, 0, None, None
        try:
            with requests.post(f"{f['url'].rstrip('/')}/v1/chat/completions", json=payload, headers=headers,
                               stream=True, timeout=(5, 600)) as r:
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
        tok_s = (timings or {}).get("predicted_per_second") or (out_tokens / (end - first) if first and end > first else None)
        yield ev({"done": True, "usage": usage, "engine": f["kind"], "model": f["label"],
                  "ttft_s": num(first - start, 2) if first else None, "tok_s": num(tok_s),
                  "tokens": out_tokens, "seconds": num(end - start)})

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


class ProxyChatIn(BaseModel):
    messages: list[dict]


@router.post("/api/strata/chat")
def proxy_chat(c: ProxyChatIn):
    """One-shot (non-streaming) reply from the local model. The path is from the Strata days; kept for scripts."""
    found = local.find(load())
    if not found:
        raise HTTPException(503, "No local model is running")
    url = re.sub(r"/v1/?$", "", found["url"].rstrip("/"))
    try:
        r = requests.post(f"{url}/v1/chat/completions", json={"messages": c.messages, "stream": False}, timeout=300,
                          headers={"Authorization": f"Bearer {found['api_key']}"} if found["api_key"] else {})
        r.raise_for_status()
        return {"reply": r.json()["choices"][0]["message"]["content"]}
    except Exception as e:
        raise HTTPException(502, f"Local model error: {e}")
