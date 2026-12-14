"""Memory tools: remember, recall, forget (stored by chat/memory.py)."""
from ..policy import ASK
from .base import S, tool

# remember is auto, but asks once the turn has read outside text (so a web page or email can't plant memories)
@tool("remember", "Save something Vivaan wants remembered. kind=fact for short facts, note for longer text.",
      {"text": S("what to remember"), "kind": S("fact or note", optional=True), "title": S("note title", optional=True)},
      guard_when_tainted=True)
def remember(args, ctx):
    from .. import memory
    return memory.remember(args["text"], args.get("kind") or "fact", args.get("title") or "")


@tool("recall", "Search saved facts and notes by keywords.", {"query": S("keywords")})
def recall(args, ctx):
    from .. import memory
    return memory.recall(args["query"])


@tool("forget", "Delete a saved fact or note by id.", {"kind": S("fact or note"), "id": S("id", type_="integer")}, tier=ASK)
def forget(args, ctx):
    from .. import memory
    return memory.forget(args.get("kind") or "fact", args["id"])
