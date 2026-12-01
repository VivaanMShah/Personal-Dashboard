"""CLI.
  dash serve                 start dashboard (auto refreshes every hour)
  dash refresh [--brief]     refresh now (--brief forces a new Claude brief)
  dash add "title" [--due 2026-11-25T23:59] [--p 1]
  dash tasks                 list your open tasks
  dash done <id>             check one off
  dash brief                 print the latest brief in the terminal
  dash jarvis stop|log      stop Jarvis / show its last 20 actions
  dash auth google           one-time Google login (run on the PC, not over SSH)
"""
import argparse
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agent import config, refresh, store  # noqa: E402


def _post(path, body=None):
    port = config.load()["server"]["port"]
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=json.dumps(body or {}).encode(),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    return json.loads(urllib.request.urlopen(req, timeout=5).read())


def main():
    p = argparse.ArgumentParser(prog="dash", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve")
    r = sub.add_parser("refresh"); r.add_argument("--brief", action="store_true")
    a = sub.add_parser("add"); a.add_argument("title"); a.add_argument("--due"); a.add_argument("--p", type=int, default=2)
    sub.add_parser("tasks")
    d = sub.add_parser("done"); d.add_argument("id", type=int)
    sub.add_parser("brief")
    jv = sub.add_parser("jarvis"); jv.add_argument("action", choices=["stop", "log"])
    au = sub.add_parser("auth"); au.add_argument("service", choices=["google"])
    args = p.parse_args()

    if args.cmd == "serve":
        import uvicorn
        if sys.stdout is None or sys.stderr is None:  # pythonw (auto-start) has no console
            log = open(config.DATA / "server.log", "a", buffering=1, encoding="utf-8")
            sys.stdout = sys.stderr = log
        s = config.load()["server"]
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
    elif args.cmd == "jarvis":
        if args.action == "stop":
            print("stopped", _post("/api/jarvis/stop").get("stopped"), "session(s)")
        else:
            for line in (config.DATA / "jarvis_log.jsonl").read_text(encoding="utf-8").splitlines()[-20:]:
                e = json.loads(line); print(e["ts"], e.get("decision"), e.get("by", ""), e["tool"], json.dumps(e.get("args"))[:80])
    elif args.cmd == "auth":
        from agent.sources import google_src
        google_src.get_creds(config.load(), interactive=True); print("Google authorized")


if __name__ == "__main__":
    main()
