"""A small, page-friendly digest of Basalt's /metrics + /v1/status (speed, context, GPU, totals)."""
import requests


def get_json(url, path, key, timeout=2):
    """GET url+path as JSON, or None if it fails."""
    try:
        r = requests.get(f"{url.rstrip('/')}{path}", timeout=timeout,
                         headers={"Authorization": f"Bearer {key}"} if key else {})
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
        "engine": "basalt", "model": eng.get("model") or st.get("model"),
        "state": live.get("state") or "idle", "phase": live.get("phase"),
        "load_pct": (live.get("load") or {}).get("percent") if live.get("load") else None,
        "max_context": eng.get("max_context") or (st.get("context") or {}).get("native"),
        "live": {"tok_s": live.get("tok_s"), "generated": live.get("generated"), "prompt_tokens": live.get("prompt_tokens"),
                 "elapsed_s": live.get("elapsed_s"), "queued": live.get("queued")},
        "last": {"decode_tok_s": last.get("decode_tok_s"), "ttft_s": last.get("ttft_s"),
                 "prefill_tok_s": num(read / (last["prompt_ms"] / 1000)) if last.get("prompt_ms") and read > 0 else None,
                 "output_tokens": last.get("output_tokens"), "prompt_tokens": last.get("prompt_tokens"),
                 "reused": last.get("reused"),
                 "draft_accept": num(100 * last["drafts_accepted"] / last["drafts_offered"], 0)
                 if last.get("drafts_offered") else None} if last else None,
        "recent": [r["decode_tok_s"] for r in reqs[:24]][::-1],
        "best": (m.get("best") or {}).get("decode", {}).get("tok_s"),
        "totals": {"requests": tot.get("requests"), "prompt": prompt, "output": tot.get("written"),
                   "cache_hit_pct": num(100 * reused / prompt, 0) if prompt else None,
                   "since": tot.get("since")},
        "gpu": {"name": gpu.get("name"), "used_mib": gpu.get("used_mib"), "total_mib": gpu.get("total_mib"),
                "util": gpu.get("util_pct"), "temp": gpu.get("temp_c"), "power": gpu.get("power_w")} if gpu else None,
        "ram": ram or None, "uptime_s": st.get("uptime_s"),
    }
