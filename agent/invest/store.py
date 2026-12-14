"""Tiny JSON-file helpers shared by the invest modules (one file per feature in data/)."""
import json
import os
import threading

from ..config import DATA

_LOCK = threading.RLock()


def read(name: str, default):
    try:
        return json.loads((DATA / name).read_text(encoding="utf-8"))
    except Exception:
        return default


def write(name: str, value) -> None:
    with _LOCK:
        DATA.mkdir(parents=True, exist_ok=True)
        tmp = DATA / (name + ".tmp")
        tmp.write_text(json.dumps(value, indent=1, default=str), encoding="utf-8")
        os.replace(tmp, DATA / name)


def lock():
    return _LOCK
