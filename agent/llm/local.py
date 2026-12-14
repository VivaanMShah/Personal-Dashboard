"""Which local model to talk to. Every local-model call in the dashboard goes through find().

Normally config.toml has only [basalt], so Basalt is the only model used. The other steps are kept for
setups that add those sections back. Order (each step only if its section is in config.toml):
  0. [basalt] url, if a model is loaded there
  1. [llamacpp] url, if a model answers there
  2. a llama.cpp `llama-server` on a usual port (only when [llamacpp] exists and autodetect isn't false)
  3. Strata ([strata] url + api_key), if it has a model loaded
Results are cached for 30s so the hourly/90s loops don't probe ports on every call.
"""
import time

import requests

PORTS = [8099, 8080, 8081, 8082, 8083, 8000, 8001, 5000, 5001, 1234]
_cache = {"at": 0.0, "val": None, "key": None}


def _models(url, key=None, timeout=1.5):
    """[(id, owned_by)] of loaded models, or None if nothing answers there."""
    try:
        r = requests.get(f"{url.rstrip('/')}/v1/models", timeout=timeout,
                         headers={"Authorization": f"Bearer {key}"} if key else {})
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
            val = {"kind": "basalt", "url": ba["url"], "api_key": ba.get("api_key", ""), "model": ms[0][0], "label": ms[0][0]}
    if not val and lc.get("url"):
        ms = _models(lc["url"], lc.get("api_key"))
        if ms:
            val = {"kind": "llamacpp", "url": lc["url"], "api_key": lc.get("api_key", ""), "model": lc.get("model") or None,
                   "label": ms[0][0]}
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
            val = {"kind": "strata", "url": st["url"], "api_key": st.get("api_key", ""), "model": st.get("model") or None,
                   "label": ms[0][0]}
    _cache.update(at=time.time(), val=val, key=key)
    return val


def client(cfg, timeout=300):
    """A ready LocalLLM client for the model find() picks, or None when no model is running."""
    from .client import LocalLLM
    f = find(cfg)
    if not f:
        return None
    return LocalLLM(f["url"], f["model"], timeout=timeout, api_key=f["api_key"])
