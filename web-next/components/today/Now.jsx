"use client";
// Now: the one next thing (a meeting soon, something due today, a decision, an overdue task) and a focus timer.
// Focus runs on the PC (agent/focus.py via /api/focus/*): silences Windows notifications, minimizes windows, holds alerts until
// you're done, optionally closes [focus] close_apps and opens the task's link; all undone at the end. Logged to history.
import { useEffect, useState } from "react";
import { api, due } from "../shared/api";

const OPTS_KEY = "dash.focusOpts";
const OPTS = [
  ["silence", "Silence notifications"],
  ["minimize", "Minimize windows"],
  ["hold", "Hold alerts"],
  ["close", "Close distracting apps"],
];
const LENGTHS = [15, 25, 50, 90];

function pickNext(S, decisions) {
  const now = new Date();
  const tasks = (S?.tasks || []).map((t) => ({ t, d: due(t.due) }));
  const overdue = tasks.filter((x) => x.d && x.d < now).sort((a, b) => b.d - a.d)[0]; // the latest, not the stalest
  const soon = (S?.calendar || [])
    .map((e) => ({ e, d: due(e.due) }))
    .filter((x) => x.d && x.d > now && x.d - now < 2 * 36e5)
    .sort((a, b) => a.d - b.d)[0];
  const next = tasks.filter((x) => x.d && x.d >= now).sort((a, b) => a.d - b.d)[0];
  const dec = (decisions || [])[0];
  if (soon) return { kind: "Coming up", title: soon.e.title, when: soon.d, url: soon.e.url };
  if (next && next.d - now < 864e5) return { kind: "Next", title: next.t.title, when: next.d, task: next.t };
  if (dec) return { kind: "Decide", title: dec.title, sub: dec.why };
  if (overdue) return { kind: "Overdue", title: overdue.t.title, when: overdue.d, task: overdue.t };
  if (next) return { kind: "Next", title: next.t.title, when: next.d, task: next.t };
  const any = (S?.tasks || [])[0];
  return any
    ? { kind: "Anytime", title: any.title, task: any }
    : { kind: "Clear", title: "Nothing pressing. Pick something you want to do." };
}

const fmtLeft = (ms) => {
  const s = Math.max(0, Math.round(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};
const rel = (d) => {
  const m = Math.round((d - new Date()) / 6e4);
  const a = Math.abs(m);
  const t = a < 60 ? `${a}m` : a < 1440 ? `${Math.round(a / 60)}h` : `${Math.round(a / 1440)}d`;
  return m < 0 ? `${t} ago` : `in ${t}`;
};

export default function Now({ S, reload }) {
  const [dec, setDec] = useState([]);
  const [focus, setFocus] = useState(null); // server state: {title, started, ends, minutes, did, held, opts}
  const [opts, setOpts] = useState({ silence: true, minimize: true, hold: true, close: false });
  const [showOpts, setShowOpts] = useState(false);
  const [err, setErr] = useState("");
  const [len, setLen] = useState(25);
  const [, tick] = useState(0);
  const [stats, setStats] = useState(null);
  const [full, setFull] = useState(false);

  useEffect(() => {
    try {
      setOpts((o) => ({ ...o, ...JSON.parse(localStorage.getItem(OPTS_KEY) || "{}") }));
    } catch {}
    api("/api/decisions?limit=3")
      .then((d) => setDec(d.decisions))
      .catch(() => {});
    const sync = () =>
      api("/api/focus")
        .then((s) => {
          setStats(s);
          setFocus(s.state || null);
        })
        .catch(() => {});
    sync();
    const t = setInterval(() => tick((x) => x + 1), 1000);
    const s = setInterval(sync, 15000); // the server ends sessions on time even if this page is closed
    return () => {
      clearInterval(t);
      clearInterval(s);
    };
  }, []);
  useEffect(() => {
    const k = (e) => e.key === "Escape" && setFull(false);
    addEventListener("keydown", k);
    return () => removeEventListener("keydown", k);
  }, []);

  const n = pickNext(S, dec);
  const left = focus ? new Date(focus.ends).getTime() - Date.now() : 0;
  const setOpt = (k, v) => {
    const o = { ...opts, [k]: v };
    setOpts(o);
    localStorage.setItem(OPTS_KEY, JSON.stringify(o));
  };

  const start = async () => {
    setErr("");
    try {
      const r = await api("/api/focus/start", "POST", {
        title: n.title,
        minutes: len,
        opts: { ...opts, open: n.url || n.task?.url || "" },
      });
      setFocus(r.state);
      setStats(r);
    } catch (e) {
      setErr(e.message);
    }
  };
  const stop = async (completed) => {
    const r = await api(`/api/focus/stop?completed=${completed}`, "POST").catch(() => null);
    setFocus(null);
    if (r) setStats(r);
  };
  useEffect(() => {
    if (focus && left <= -2000)
      api("/api/focus")
        .then((s) => {
          setStats(s);
          setFocus(s.state || null);
        })
        .catch(() => {});
  });
  const doneTask = async () => {
    const t = n.task;
    if (!t) return;
    setErr("");
    try {
      if (t.source === "notion") await api(`/api/notion/tasks/${t.id}/status`, "POST", {});
      else if (t.source === "mine") await api(`/api/tasks/${t.id}/done`, "POST", {});
      else await api("/api/tasks/dismiss", "POST", { key: t.key, title: t.title }); // Canvas: you handed it in
    } catch (e) {
      setErr(`Couldn't mark it done: ${e.message}`);
    }
    reload && reload();
  };

  const body = (
    <>
      <div className="now-what">
        <div className="now-k">
          {focus ? "Focusing" : n.kind}
          {n.when && !focus ? ` · ${rel(n.when)}` : ""}
        </div>
        <div className="now-t">
          {focus ? (
            focus.title
          ) : n.url ? (
            <a href={n.url} target="_blank" rel="noreferrer">
              {n.title}
            </a>
          ) : (
            n.title
          )}
        </div>
        {!focus && n.sub && <div className="dim s now-sub">{n.sub}</div>}
        {stats?.week_min > 0 && !focus && (
          <div className="dim s now-st">
            Focused {stats.today_min ? `${stats.today_min}m today · ` : ""}
            {stats.week_min}m this week
          </div>
        )}
      </div>
      <div className="now-do">
        {focus ? (
          <>
            <div className="now-timer">{fmtLeft(left)}</div>
            <div className="now-bar">
              <i style={{ width: `${Math.min(100, 100 - (left / (focus.minutes * 6e4)) * 100)}%` }} />
            </div>
            {!!focus.did?.length && (
              <div className="now-did dim s">
                {focus.did.join(" · ")}
                {focus.held?.length ? ` · ${focus.held.length} held` : ""}
              </div>
            )}
            <div className="now-a">
              <button className="btn sm" onClick={() => stop(false)}>
                Stop
              </button>
              <button className="btn sm acc" onClick={() => stop(true)}>
                Done early
              </button>
            </div>
          </>
        ) : (
          <div className="now-a">
            <div className="seg">
              {LENGTHS.map((m) => (
                <button key={m} className={len === m ? "on" : ""} onClick={() => setLen(m)}>
                  {m}m
                </button>
              ))}
            </div>
            <button className="btn sm acc" onClick={start}>
              Start focus
            </button>
            {n.task && (
              <button className="btn sm" onClick={doneTask}>
                Mark done
              </button>
            )}
            <button className="link now-ob" onClick={() => setShowOpts(!showOpts)} aria-expanded={showOpts}>
              Options
            </button>
            <button className="link now-ob" onClick={() => setFull(true)}>
              Full screen
            </button>
          </div>
        )}
        {!focus && showOpts && (
          <div className="now-opts">
            {OPTS.map(([k, l]) => (
              <label key={k} className="s">
                <input type="checkbox" checked={!!opts[k]} onChange={(e) => setOpt(k, e.target.checked)} /> {l}
                {k === "close" && (
                  <span className="dim">
                    {" "}
                    ({stats?.close_apps?.length ? stats.close_apps.join(", ") : "set [focus] close_apps in config.toml"}
                    )
                  </span>
                )}
              </label>
            ))}
            <div className="dim s">
              Everything is undone when focus ends. Deadlines and meetings still come through.
            </div>
          </div>
        )}
        {err && <div className="down s">{err}</div>}
      </div>
    </>
  );

  return (
    <>
      <section className={`card now ${focus ? "on" : ""}`}>{body}</section>
      {full && (
        <div className="now-full" onClick={(e) => e.target === e.currentTarget && setFull(false)}>
          <div className="now-full-in">
            {body}
            <button className="link now-x" onClick={() => setFull(false)}>
              Esc to leave
            </button>
          </div>
        </div>
      )}
    </>
  );
}
