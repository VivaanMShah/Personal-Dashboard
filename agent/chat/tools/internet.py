"""Internet tools: web search, news search, page reader (all external text). See chat/web.py."""
from .base import S, tool

@tool("web_search", "Search the internet. Returns titles, links and snippets. Follow up with read_webpage for details.",
      {"query": S("search terms")}, external=True)
def web_search(args, ctx):
    from .. import web
    rows = web.search(args["query"], 6, ctx.cfg)
    return "\n".join(f"{i + 1}. {r['title']}\n   {r['url']}\n   {r['snippet']}" for i, r in enumerate(rows)) or "no results"


@tool("news_search", "Recent news articles about a topic (titles, sources, dates, links). Best for anything that "
      "happened in the last few days.", {"query": S("topic")}, external=True)
def news_search(args, ctx):
    from .. import web
    rows = web.news(args["query"], 8)
    return "\n".join(f"{i + 1}. {r['title']} ({r.get('source') or ''}, {r.get('date') or ''})\n   {r['url']}"
                     + (f"\n   {r['snippet'][:200]}" if r.get("snippet") else "") for i, r in enumerate(rows)) or "no news found"


@tool("read_webpage","Read a public web page as plain text (first ~6000 characters).", {"url": S("http(s) address")},
      external=True)
def read_webpage(args, ctx):
    from .. import web
    return web.fetch(args["url"])
