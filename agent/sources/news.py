"""Headlines from RSS. Titles only, no article bodies (keeps the Claude brief cheap)."""
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import feedparser
import requests

UA = {"User-Agent": "Mozilla/5.0 (personal dashboard)"}


def _one(url, n):
    r = requests.get(url, headers=UA, timeout=15)
    r.raise_for_status()
    feed = feedparser.parse(r.content)
    src = feed.feed.get("title") or urlparse(url).netloc
    return [
        {"title": e.get("title", "").strip(), "url": e.get("link"), "source": src,
         "published": e.get("published") or e.get("updated", "")}
        for e in feed.entries[:n]
    ]


def fetch(feeds, per_feed=6):
    items, errors = [], []
    with ThreadPoolExecutor(6) as ex:
        futs = {ex.submit(_one, u, per_feed): u for u in feeds}
        for f, u in futs.items():
            try:
                items += f.result()
            except Exception as e:
                errors.append(f"{urlparse(u).netloc}: {e}")
    seen, out = set(), []
    for it in items:
        key = it["title"].lower()[:60]
        if it["title"] and key not in seen:
            seen.add(key)
            out.append(it)
    return out, errors
