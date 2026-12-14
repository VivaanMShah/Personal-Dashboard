"""Tools that act on the PC: PowerShell, apps, URLs, clipboard, notifications, and asking Claude."""
import json
import os

from ..policy import ASK
from .base import S, ps, run_proc, tool

@tool("run_powershell", "Run a PowerShell command on the PC (30s timeout, no prompts). Returns output.",
      {"command": S("PowerShell command")}, tier=ASK, command_arg="command", external=True)
def run_powershell(args, ctx):
    timeout = ctx.cfg.get("jarvis", {}).get("powershell_timeout", 30)
    return run_proc(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                     "-Command", args["command"]], ctx, timeout)


@tool("open_app", "Open an app by name or path (e.g. notepad, spotify, code).", {"name": S("app name or path")},
      tier=ASK, command_arg="name")
def open_app(args, ctx):
    return ps(f"Start-Process -FilePath {json.dumps(args['name'])}", ctx)


@tool("open_url", "Open an http(s) URL in the default browser.", {"url": S("http or https URL")}, tier=ASK)
def open_url(args, ctx):
    u = args["url"]
    if not u.lower().startswith(("http://", "https://")):
        raise ValueError("only http(s) URLs")
    os.startfile(u)
    return f"opened {u}"


@tool("get_clipboard", "Read the clipboard text.", external=True)
def get_clipboard(args, ctx):
    return ps("Get-Clipboard -Raw", ctx)


@tool("set_clipboard", "Put text on the clipboard.", {"text": S("text")}, tier=ASK)
def set_clipboard(args, ctx):
    run_proc(["powershell", "-NoProfile", "-NonInteractive", "-Command", "$input | Set-Clipboard"], ctx, 10,
             input_text=args["text"])
    return "clipboard set"


@tool("notify", "Show a Windows notification.", {"title": S("title"), "message": S("message")})
def notify(args, ctx):
    t, m = (json.dumps(args.get(k, ""))[1:-1].replace("'", "''") for k in ("title", "message"))
    script = (
        "[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]>$null;"
        "$x=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
        f"$n=$x.GetElementsByTagName('text');$n.Item(0).InnerText='{t}';$n.Item(1).InnerText='{m}';"
        "$a='{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe';"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($a).Show([Windows.UI.Notifications.ToastNotification]::new($x))")
    ps(script, ctx)
    return "notified"


@tool("escalate_to_claude", "Ask Claude (cloud, costs tokens) for help with something hard. Vivaan sees and approves the exact prompt.",
      {"prompt": S("the full prompt to send to Claude")}, tier=ASK, external=True)
def escalate_to_claude(args, ctx):
    from ...llm import claude_cli
    model = ctx.cfg.get("jarvis", {}).get("claude_model", "haiku")
    return claude_cli.run(claude_cli.find_exe(), model, args["prompt"],
                             system="You are helping a local assistant. Be concise.")
