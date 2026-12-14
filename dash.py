"""The `dash` command (dash.cmd runs this with the project's .venv).
  dash serve                 start dashboard (auto refreshes every hour)
  dash refresh [--brief]     refresh now (--brief forces a new Claude brief)
  dash add "title" [--due 2026-11-25T23:59] [--p 1]
  dash tasks                 list your open tasks
  dash done <id>             check one off
  dash brief                 print the latest brief in the terminal
  dash chat stop|log         stop the Chat agent / show its last 20 tool calls (`dash jarvis` still works)
  dash auth google           one-time Google login (run on the PC, not over SSH)
  dash agent on|off|status [model|bot|all] [--url URL] [--force]
                             turn the local model and Hermes bots on/off. Works from another computer on your
                             Tailscale: pass --url (or set DASH_URL) to https://<pc>.<tailnet>.ts.net/hermes
  dash autostart on|off|status   start the server hidden at Windows login (restarts if it crashes)
"""
import argparse
import json
import os
import socket
import subprocess
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def agent_power(argv):
    """`dash agent ...`. Standard library only and no config.toml, so a bare clone on another computer can run it."""
    p = argparse.ArgumentParser(prog="dash agent")
    p.add_argument("action", choices=["on", "off", "status"], nargs="?", default="status")
    p.add_argument("what", choices=["model", "bot", "all"], nargs="?", default="all")
    p.add_argument("--url", default=os.environ.get("DASH_URL") or "http://127.0.0.1:8787", help="dashboard address (or set DASH_URL)")
    p.add_argument("--force", action="store_true", help="stop the bots even if they're in the middle of something")
    a = p.parse_args(argv)
    body = None if a.action == "status" else json.dumps({"what": a.what, "on": a.action == "on", "force": a.force}).encode()
    req = urllib.request.Request(a.url.rstrip("/") + "/api/power", data=body, headers={"Content-Type": "application/json", "X-Dash": "1"})
    try:
        s = json.loads(urllib.request.urlopen(req, timeout=180).read())
    except OSError as e:
        sys.exit(f"can't reach the dashboard at {a.url}: {e}\nIs the PC awake, and is this computer on your Tailscale?")
    print(f"model: {s['model']['state']}" + (f" ({s['model']['name']})" if s["model"].get("name") else ""))
    print(f"bots:  {s['bot']['state']}" + (f" ({', '.join(b['name'] for b in s['bot']['bots'])})" if s["bot"].get("bots") else ""))
    for k, v in (s.get("errors") or {}).items():
        print(f"{k} failed: {v}" + (" (add --force to interrupt it)" if k == "bot" and a.action == "off" and not a.force else ""))
    sys.exit(1 if s.get("errors") else 0)


if __name__ == "__main__" and sys.argv[1:2] == ["agent"]:
    agent_power(sys.argv[2:])

from agent import config, refresh, store  # noqa: E402


def _post(path, body=None):
    port = config.load()["server"]["port"]
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=json.dumps(body or {}).encode(),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    return json.loads(urllib.request.urlopen(req, timeout=5).read())


TASK = "VivaanDashboard"
ROOT = os.path.dirname(os.path.abspath(__file__))


def _running(host, port):
    try:
        with socket.create_connection((host if host != "0.0.0.0" else "127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def _ps(script):
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


def _log_to_file():
    if sys.stdout is None or sys.stderr is None:  # pythonw (auto-start) has no console
        log = open(config.DATA / "server.log", "a", buffering=1, encoding="utf-8")
        sys.stdout = sys.stderr = log


def keepalive():
    """Watchdog for the login task: keep `dash serve` up. If something else is already serving
    (e.g. a manual `dash serve`), just wait; if the server dies, start it again within ~30s."""
    import time
    from datetime import datetime
    _log_to_file()
    s = config.load()["server"]
    while True:
        if _running(s["host"], s["port"]):
            time.sleep(30)
            continue
        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] keepalive: starting server", flush=True)
        child = subprocess.Popen([sys.executable, os.path.join(ROOT, "dash.py"), "serve"], cwd=ROOT,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        code = child.wait()
        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] keepalive: server exited ({code})", flush=True)
        time.sleep(5)


def autostart(action):
    """Windows Task Scheduler entry: run `pythonw dash.py serve` at login, hidden; retry if it crashes."""
    py = os.path.join(ROOT, ".venv", "Scripts", "pythonw.exe")
    if action == "on":
        if not os.path.exists(py):
            sys.exit(f"missing {py}: run scripts/setup.ps1 first")
        code, out = _ps(
            f"$a = New-ScheduledTaskAction -Execute '{py}' -Argument '\"{os.path.join(ROOT, 'dash.py')}\" serve --keepalive' -WorkingDirectory '{ROOT}';"
            "$u = \"$env:USERDOMAIN\\$env:USERNAME\";"
            "$t = New-ScheduledTaskTrigger -AtLogOn -User $u;"
            "$p = New-ScheduledTaskPrincipal -UserId $u -LogonType Interactive -RunLevel Limited;"
            "$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable "
            "-RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew;"
            f"Register-ScheduledTask -TaskName '{TASK}' -Description 'Personal dashboard server (dash serve)' -Action $a -Trigger $t -Principal $p -Settings $s -Force | Out-Null;"
            f"Start-ScheduledTask -TaskName '{TASK}'")
        print("autostart on: the dashboard starts hidden when you log in" if code == 0 else f"failed: {out}")
    elif action == "off":
        code, out = _ps(f"Stop-ScheduledTask -TaskName '{TASK}' -ErrorAction SilentlyContinue; Unregister-ScheduledTask -TaskName '{TASK}' -Confirm:$false")
        print("autostart off (the server that's running now stays up until you log out)" if code == 0 else f"failed: {out}")
    else:
        code, out = _ps(f"$t = Get-ScheduledTask -TaskName '{TASK}' -ErrorAction SilentlyContinue; if ($t) {{ $i = $t | Get-ScheduledTaskInfo; \"on ($($t.State)), last start $($i.LastRunTime)\" }} else {{ 'off' }}")
        s = config.load()["server"]
        print(f"autostart: {out}")
        print(f"server: {'running' if _running(s['host'], s['port']) else 'not running'} on port {s['port']}")


def main():
    p = argparse.ArgumentParser(prog="dash", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sv = sub.add_parser("serve"); sv.add_argument("--keepalive", action="store_true", help="restart the server if it stops (used by autostart)")
    r = sub.add_parser("refresh"); r.add_argument("--brief", action="store_true")
    a = sub.add_parser("add"); a.add_argument("title"); a.add_argument("--due"); a.add_argument("--p", type=int, default=2)
    sub.add_parser("tasks")
    d = sub.add_parser("done"); d.add_argument("id", type=int)
    sub.add_parser("brief")
    ch = sub.add_parser("chat", aliases=["jarvis"]); ch.add_argument("action", choices=["stop", "log"])
    au = sub.add_parser("auth"); au.add_argument("service", choices=["google"])
    at = sub.add_parser("autostart"); at.add_argument("action", choices=["on", "off", "status"], nargs="?", default="status")
    args = p.parse_args()

    if args.cmd == "serve":
        if args.keepalive:
            return keepalive()
        import uvicorn
        _log_to_file()
        s = config.load()["server"]
        if _running(s["host"], s["port"]):  # login task + a manual `dash serve`: keep the one that's up
            print(f"dashboard already running on port {s['port']}")
            return
        uvicorn.run("agent.server:app", host=s["host"], port=s["port"], log_level="warning")
    elif args.cmd == "refresh":
        try:  # prefer telling the running server so the page updates
            _post("/api/refresh", {"brief": args.brief})
            print("refresh started (server)")
        except Exception:
            snap = refresh.run(force_brief=args.brief)
            print(f"refreshed {snap.get('updated')}; errors: {list(snap.get('errors', {})) or 'none'}")
    elif args.cmd == "add":
        print("added", store.add_task(args.title, args.due, args.p))
    elif args.cmd == "tasks":
        for t in store.list_tasks():
            print(f"{t['id']:>3}  {t['title']}" + (f"  (due {t['due']})" if t["due"] else ""))
    elif args.cmd == "done":
        store.set_done(args.id); print("done")
    elif args.cmd == "brief":
        snap = refresh.read() or {}
        b = snap.get("brief") or {}
        print(f"[{b.get('at')}]\n{b.get('text') or 'no brief yet'}")
    elif args.cmd in ("chat", "jarvis"):
        if args.action == "stop":
            print("stopped", _post("/api/chat/stop").get("stopped"), "session(s)")
        else:
            for line in (config.DATA / "jarvis_log.jsonl").read_text(encoding="utf-8").splitlines()[-20:]:
                e = json.loads(line); print(e["ts"], e.get("decision"), e.get("by", ""), e["tool"], json.dumps(e.get("args"))[:80])
    elif args.cmd == "autostart":
        autostart(args.action)
    elif args.cmd == "auth":
        from agent.sources import google_src
        google_src.get_creds(config.load(), interactive=True); print("Google authorized")


if __name__ == "__main__":
    main()
