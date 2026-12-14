"""One door for every small AI job (brief, ideas, email check, Today's ask box, breaking-news scoring).

They all run on your local model (see local.py). Claude is used only if you turn on [ai] claude_fallback
in config.toml; otherwise, when the local model is off, the job is skipped and the dashboard keeps
showing the last result.
"""
from . import claude_cli, local


class LocalOff(RuntimeError):
    """No local model is running (and Claude fallback is off)."""


def small(prompt, cfg, system=None, timeout=180):
    """(text, label). label is who wrote it, e.g. "Qwen4-35B-A3B" or "Claude Haiku"."""
    found = local.find(cfg)
    if found:
        llm = local.client(cfg, timeout=timeout)
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        try:
            text = (llm.complete(msgs).get("content") or "").strip()
            if text:
                return text, found["label"]
        except Exception as e:
            if not fallback(cfg):
                raise LocalOff(f"local model failed: {str(e)[:120]}")
    if not fallback(cfg):
        raise LocalOff("local model is off")
    model = cfg.get("brief", {}).get("model", "haiku")
    text = claude_cli.run(claude_cli.find_exe(), model, prompt, system=system or claude_cli.DEFAULT_SYSTEM)
    return text, f"Claude {model.title()}"


def fallback(cfg) -> bool:
    """True when [ai] claude_fallback lets a job go to Claude while the local model is off."""
    return bool(cfg.get("ai", {}).get("claude_fallback", False))
