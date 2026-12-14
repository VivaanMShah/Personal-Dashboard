"""Paths (ROOT, DATA, SECRETS) and config.toml: load() reads it fresh each call, set_values() edits lines in place."""
import json
import os
import threading
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SECRETS = ROOT / "secrets"
DATA.mkdir(exist_ok=True)
SECRETS.mkdir(exist_ok=True)
_write_lock = threading.Lock()


def load() -> dict:
    """config.toml as a dict (config.example.toml until you make one). Cheap enough to call per request."""
    path = ROOT / "config.toml"
    if not path.exists():
        path = ROOT / "config.example.toml"
    with open(path, "rb") as f:
        return tomllib.load(f)


def resolve(p: str) -> Path:
    """A config path, relative to the project folder unless absolute."""
    path = Path(p)
    return path if path.is_absolute() else ROOT / path


def _split_comment(rest: str) -> tuple[str, str]:
    """('value', '# comment') of what follows the `=`; a # inside quotes belongs to the value."""
    quote = None
    for i, ch in enumerate(rest):
        if quote:
            if ch == quote and not (quote == '"' and rest[i - 1] == "\\"):
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#":
            return rest[:i].strip(), rest[i:]
    return rest.strip(), ""


def _edit(text: str, section: str, key: str, value) -> str:
    lines = text.splitlines()
    val = json.dumps(value, ensure_ascii=False)
    cur, start = None, None
    for i, ln in enumerate(lines):
        st = ln.strip()
        if st.startswith("[") and _split_comment(st)[0].endswith("]") and "=" not in st.split("#")[0]:
            if cur == section:
                lines.insert(i, f"{key} = {val}")
                break
            cur = _split_comment(st)[0][1:-1]
            start = i if cur == section else start
        elif cur == section and "=" in st and st.split("=")[0].strip() == key:
            end = i  # an array can run over several lines: replace all of them
            while end < len(lines) - 1:
                try:
                    tomllib.loads("\n".join(lines[i:end + 1]))
                    break
                except tomllib.TOMLDecodeError:
                    end += 1
            comment = _split_comment(ln.split("=", 1)[1])[1] if end == i else ""
            lines[i:end + 1] = [f"{key} = {val}" + (f"  {comment}" if comment else "")]
            break
    else:
        if start is None:
            lines += ["", f"[{section}]"]
        lines.append(f"{key} = {val}")
    return "\n".join(lines) + "\n"


def set_values(changes) -> None:
    """Change [(section, key, value)] in config.toml, keeping comments. The result is parsed and compared before the
    file is swapped in, so a bad edit can't leave you with a config that doesn't load."""
    path = ROOT / "config.toml"
    with _write_lock:
        text = (path if path.exists() else ROOT / "config.example.toml").read_text(encoding="utf-8")
        want = tomllib.loads(text)
        for section, key, value in changes:
            text = _edit(text, section, key, value)
            want.setdefault(section, {})[key] = value
        if tomllib.loads(text) != want:
            raise ValueError("Couldn't edit config.toml safely, so nothing was changed")
        tmp = path.with_name("config.tmp.toml")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)


def set_value(section: str, key: str, value) -> None:
    set_values([(section, key, value)])
