"""Paths (ROOT, DATA, SECRETS) and config.toml: load() reads it fresh each call, set_value() edits one line."""
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SECRETS = ROOT / "secrets"
DATA.mkdir(exist_ok=True)
SECRETS.mkdir(exist_ok=True)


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


def set_value(section: str, key: str, value) -> None:
    """Change one `key = value` line inside [section] of config.toml (keeps comments)."""
    import json
    path = ROOT / "config.toml"
    if not path.exists():
        path.write_text((ROOT / "config.example.toml").read_text(encoding="utf-8"), encoding="utf-8")
    lines = path.read_text(encoding="utf-8").splitlines()
    val = json.dumps(value)
    cur, start, done = None, None, False
    for i, ln in enumerate(lines):
        st = ln.strip()
        if st.startswith("[") and st.endswith("]"):
            if cur == section and not done:
                lines.insert(i, f"{key} = {val}"); done = True; break
            cur = st[1:-1]
            if cur == section:
                start = i
        elif cur == section and st.split("=")[0].strip() == key:
            comment = ln[ln.index("#"):] if "#" in ln.split("=", 1)[1] else ""
            lines[i] = f"{key} = {val}" + (f"  {comment}" if comment else ""); done = True; break
    if not done:
        if start is None:
            lines += ["", f"[{section}]"]
        lines.append(f"{key} = {val}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
