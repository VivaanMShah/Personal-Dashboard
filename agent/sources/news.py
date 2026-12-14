"""Headlines from RSS: title, short summary and thumbnail for the page.
The brief only ever sees titles (see brief.digest), so summaries cost no model tokens."""
import html
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import feedparser
import requests

UA = {"User-Agent": "Mozilla/5.0 (personal dashboard)"}


_cache = {}  # url -> (etag, last_modified, items): polled every minute, so ask "changed since?" and reuse on 304


def _one(url, n):
    etag, mod, old = _cache.get(url, (None, None, None))
    hdr = {**UA, **({"If-None-Match": etag} if etag else {}), **({"If-Modified-Since": mod} if mod else {})}
    r = requests.get(url, headers=hdr if old else UA, timeout=15)
    if r.status_code == 304 and old:
        return old
    r.raise_for_status()
    items = _parse(r, url, n)
    _cache[url] = (r.headers.get("ETag"), r.headers.get("Last-Modified"), items)
    return items


def _parse(r, url, n):
    feed = feedparser.parse(r.content)
    src = feed.feed.get("title") or urlparse(url).netloc
    return [
        {"title": e.get("title", "").strip(), "url": e.get("link"), "source": _short(src, url),
         "published": e.get("published") or e.get("updated", ""),
         "summary": _summary(e), "image": _image(e)}
        for e in feed.entries[:n]
    ]


TAGS = re.compile(r"<[^>]+>")
SHORT = {"cnbc.com": "CNBC", "marketwatch.com": "MarketWatch", "bbc.co.uk": "BBC", "bbci.co.uk": "BBC",
         "npr.org": "NPR", "aljazeera.com": "Al Jazeera", "reuters.com": "Reuters", "apnews.com": "AP"}


def _short(title, url):
    """'US Top News and Analysis' -> 'CNBC': name the outlet, not the feed."""
    host = urlparse(url).netloc.lower()
    for dom, name in SHORT.items():
        if host.endswith(dom):
            return name
    return title


def _summary(e, limit=240):
    text = html.unescape(TAGS.sub(" ", e.get("summary") or e.get("description") or ""))
    text = re.sub(r"\s+", " ", text).strip()
    if text.lower().startswith((e.get("title") or "").lower()[:40]) and len(text) < len(e.get("title", "")) + 10:
        return ""  # some feeds repeat the title as the summary
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def _image(e):
    for key in ("media_thumbnail", "media_content"):
        for m in e.get(key) or []:
            if m.get("url") and (key == "media_thumbnail" or str(m.get("medium", "image")) == "image"):
                return m["url"]
    for l in e.get("links") or []:
        if str(l.get("type", "")).startswith("image/") and l.get("href"):
            return l["href"]
    return None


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
