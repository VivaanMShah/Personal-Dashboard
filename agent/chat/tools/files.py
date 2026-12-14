"""File tools, limited to the allowed folders in config [jarvis] (checked by policy.py)."""
from ..policy import ASK, expand
from .base import S, tool

@tool("list_dir", "List a folder (allowed folders only).", {"path": S("folder path")}, path_args=("path",))
def list_dir(args, ctx):
    p = expand(args["path"])
    items = sorted(p.iterdir(), key=lambda x: (x.is_file(), x.name.lower()))[:200]
    return "\n".join(f"{'f' if i.is_file() else 'd'} {i.name}" + (f"  {i.stat().st_size}b" if i.is_file() else "")
                     for i in items) or "(empty)"


@tool("read_file", "Read a text file (allowed folders only).", {"path": S("file path")},
      path_args=("path",), external=True)
def read_file(args, ctx):
    return expand(args["path"]).read_text(encoding="utf-8", errors="replace")


@tool("write_file", "Write a text file (allowed folders only). Overwrites.",
      {"path": S("file path"), "content": S("file content")}, tier=ASK, path_args=("path",))
def write_file(args, ctx):
    p = expand(args["path"])
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(args["content"], encoding="utf-8")
    return f"wrote {len(args['content'])} chars to {p}"
