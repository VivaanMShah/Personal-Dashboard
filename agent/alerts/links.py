"""One-click links (from notifications) that mark a task submitted/done.

A notification button can only open a URL, so the action is a GET. To stop any web page from
triggering it (e.g. an <img src="http://127.0.0.1:8787/a/done?...">), every link carries an HMAC
signature made with a key that never leaves this PC, and it expires.
"""
import base64
import hashlib
import hmac
import json
import secrets
import time

from ..config import SECRETS

KEY_FILE = SECRETS / "link_key"


def _key() -> bytes:
    if not KEY_FILE.exists():
        KEY_FILE.write_text(secrets.token_hex(32), encoding="utf-8")
    return bytes.fromhex(KEY_FILE.read_text(encoding="utf-8").strip())


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def make(task: dict, days=7) -> str:
    """Token for one task: {source, key, id, title}."""
    body = {"s": task.get("source"), "k": task.get("key"), "i": task.get("id"), "n": (task.get("title") or "")[:120],
            "x": int(time.time() + days * 86400)}
    raw = json.dumps(body, separators=(",", ":")).encode()
    sig = hmac.new(_key(), raw, hashlib.sha256).digest()[:16]
    return f"{_b64(raw)}.{_b64(sig)}"


def read(token: str) -> dict | None:
    try:
        raw_s, sig_s = token.split(".")
        raw = _unb64(raw_s)
        if not hmac.compare_digest(hmac.new(_key(), raw, hashlib.sha256).digest()[:16], _unb64(sig_s)):
            return None
        body = json.loads(raw)
    except Exception:
        return None
    if body.get("x", 0) < time.time():
        return None
    return {"source": body.get("s"), "key": body.get("k"), "id": body.get("i"), "title": body.get("n", "")}


def sign(payload: dict, days: float = 7) -> str:
    """Signed, expiring token for any small payload (decision links use {"d": id, "o": option})."""
    raw = json.dumps({**payload, "x": int(time.time() + days * 86400)}, separators=(",", ":")).encode()
    sig = hmac.new(_key(), b"v2|" + raw, hashlib.sha256).digest()[:16]
    return f"{_b64(raw)}.{_b64(sig)}"


def verify(token: str) -> dict | None:
    try:
        raw_s, sig_s = token.split(".")
        raw = _unb64(raw_s)
        if not hmac.compare_digest(hmac.new(_key(), b"v2|" + raw, hashlib.sha256).digest()[:16], _unb64(sig_s)):
            return None
        body = json.loads(raw)
    except Exception:
        return None
    return body if body.get("x", 0) >= time.time() else None
