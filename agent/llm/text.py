"""Helpers for reading model replies."""
import json
import re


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
