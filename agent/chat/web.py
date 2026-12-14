"""Internet access for the chat: a web search (Bing's results page, or Brave's API with a key) and a page reader.

Pages are reduced to plain text. Only public http(s) addresses: nothing on this PC or the home network,
so a web page can't steer the model into poking local servers.
"""
import html
import ipaddress
import re
import socket
from urllib.parse import parse_qs, unquote, urlparse

import requests

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"}
TAG = re.compile(r"<[^>]+>")


def _clean(s):
    return re.sub(r"\s+", " ", html.unescape(TAG.sub(" ", s or ""))).strip()


def _bing_url(href):
    """Bing wraps results as bing.com/ck/a?...&u=a1<base64 url>; unwrap to the real address."""
    import base64
    if "bing.com/ck/a" in href:
        u = parse_qs(urlparse(href).query).get("u", [""])[0]
        if u.startswith("a1"):
            b = u[2:]
            try:
                return base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)).decode("utf-8", "replace")
            except Exception:
                pass
    return href


HDR = {**UA, "Accept-Language": "en-US,en;q=0.9"}


def _bing(query, n):
    # mkt/cc + Accept-Language matter: without them Bing guesses a market and ranks badly
    r = requests.get("https://www.bing.com/search", params={"q": query, "setlang": "en", "mkt": "en-US", "cc": "US"},
                     headers=HDR, timeout=10)
    r.raise_for_status()
    out = []
    for b in re.split(r'<li class="b_algo"', r.text)[1:]:
        a = re.search(r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        if not a:
            continue
        snip = re.search(r'<p[^>]*>(.*?)</p>', b, re.S)
        out.append({"title": _clean(a.group(2)), "url": _bing_url(html.unescape(a.group(1))),
                    "snippet": _clean(snip.group(1)) if snip else ""})
        if len(out) >= n:
            break
    return out


def news(query: str, n: int = 6) -> list[dict]:
    """Recent news articles: Bing News RSS (real article links), Google News RSS if that's empty."""
    out = []
    try:
        r = requests.get("https://www.bing.com/news/search", params={"q": query, "format": "rss", "mkt": "en-US"},
                         headers=HDR, timeout=10)
        for it in re.findall(r"<item>(.*?)</item>", r.text, re.S)[:n]:
            g = lambda tag: html.unescape((re.search(rf"<{tag}>(.*?)</{tag}>", it, re.S) or [None, ""])[1])
            link = g("link")
            if "url=" in link:  # bing.com/news/apiclick.aspx?...&url=<real>
                link = unquote(parse_qs(urlparse(link).query).get("url", [link])[0])
            out.append({"title": _clean(g("title")), "url": link, "snippet": _clean(g("description")),
                        "date": g("pubDate"), "source": _clean(g("News:Source"))})
    except requests.RequestException:
        pass
    if not out:
        r = requests.get("https://news.google.com/rss/search", params={"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"},
                         headers=HDR, timeout=10)
        for it in re.findall(r"<item>(.*?)</item>", r.text, re.S)[:n]:
            g = lambda tag: html.unescape((re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", it, re.S) or [None, ""])[1])
            out.append({"title": _clean(g("title")), "url": g("link"), "snippet": "", "date": g("pubDate"),
                        "source": _clean(g("source"))})
    return out


def search(query: str, n: int = 6, cfg=None) -> list[dict]:
    """[{title, url, snippet}]. Brave Search API if [web] brave_api_key is set, else Bing (one retry), else news."""
    key = ((cfg or {}).get("web") or {}).get("brave_api_key")
    if key:
        try:
            r = requests.get("https://api.search.brave.com/res/v1/web/search", params={"q": query, "count": n},
                             headers={"X-Subscription-Token": key, "Accept": "application/json"}, timeout=10)
            r.raise_for_status()
            rows = [{"title": x.get("title", ""), "url": x.get("url", ""), "snippet": _clean(x.get("description", ""))}
                    for x in (r.json().get("web") or {}).get("results", [])[:n]]
            if rows:
                return rows
        except requests.RequestException:
            pass
    for attempt in range(2):
        try:
            rows = _bing(query, n)
            if rows:
                return rows
        except requests.RequestException:
            pass
    return news(query, n)  # Bing down or empty: at least recent articles


def _public(url: str) -> bool:
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        return False
    try:
        for info in socket.getaddrinfo(u.hostname, None):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
    except (socket.gaierror, ValueError):
        return False
    return True


BLOCKED = {401: "the site requires a login or blocks automated reading", 403: "the site blocks automated reading",
           429: "the site is rate-limiting", 451: "unavailable for legal reasons"}


def fetch(url: str, limit: int = 6000, deadline: float = 12.0) -> str:
    """Page text. Gives up after `deadline` seconds total, even on a site that trickles bytes."""
    import time
    if not _public(url):
        raise ValueError("only public http(s) pages")
    t0 = time.time()
    r = requests.get(url, headers=HDR, timeout=(5, 8), allow_redirects=True, stream=True)
    if not _public(r.url):
        raise ValueError("redirected to a non-public address")
    if r.status_code in BLOCKED or r.status_code >= 400:
        r.close()
        return f"Couldn't read it: {BLOCKED.get(r.status_code, f'HTTP {r.status_code}')}. Try another result."
    raw = b""
    for chunk in r.iter_content(32768):
        raw += chunk
        if len(raw) > 2_000_000 or time.time() - t0 > deadline:
            break
    r.close()
    ctype = r.headers.get("Content-Type", "")
    text = raw.decode(r.encoding or "utf-8", "replace")
    if "html" in ctype or "<html" in text[:500].lower():
        title = re.search(r"<title[^>]*>(.*?)</title>", text, re.S | re.I)
        text = re.sub(r"(?is)<(script|style|noscript|svg|nav|footer|header|form)[^>]*>.*?</\1>", " ", text)
        text = re.sub(r"(?i)<(br|/p|/div|/h[1-6]|/li|/tr)[^>]*>", "\n", text)
        body = "\n".join(l for l in (_clean(x) for x in text.split("\n")) if len(l) > 1)
        text = (f"# {_clean(title.group(1))}\n" if title else "") + body
    if len(text.strip()) < 200:
        return text + "\n[Very little text: the page probably needs JavaScript. Try another result.]"
    return text[:limit] + (f"\n…[cut, {len(text) - limit} more chars]" if len(text) > limit else "")
