"use client";
// Today tab: loads the snapshot, refreshes it, and lays out the cards (brief, tasks, ideas, email, headlines, alerts) on the board.
import { useEffect, useState } from "react";
import { api, due, label } from "../shared/api";
import Alerts from "./Alerts";
import Brief, { finishedTitles } from "./Brief";
import Headlines from "./Headlines";
import Tasks from "./Tasks";
import Ideas from "./Ideas";
import Email from "./Email";
import { usePrefs } from "../shared/prefs";
import Board from "./Board";
import Notes from "./Notes";
import Now from "./Now";
import Decisions from "./Decisions";
import Agent, { useAutopilot } from "./Agent";

export default function Today() {
  const { prefs } = usePrefs();
  const [S, setS] = useState(null);
  const [refreshing, setRefreshing] = useState(false);
  const [regen, setRegen] = useState(false);

  const [setup, setSetup] = useState(null);
  useEffect(() => {
    api("/api/setup")
      .then(setSetup)
      .catch(() => {});
  }, []);

  const load = () =>
    api("/api/snapshot")
      .then(setS)
      .catch(() => setS({ offline: true }));
  const [ap, loadAp] = useAutopilot();
  useEffect(() => {
    // tell the autopilot you're here (a visit after a long gap gets a catch-up)
    const here = () => document.visibilityState === "visible" && api("/api/autopilot/seen", "POST").catch(() => {});
    here();
    document.addEventListener("visibilitychange", here);
    return () => document.removeEventListener("visibilitychange", here);
  }, []);
  useEffect(() => {
    load();
    const t = setInterval(load, 15000); // the server re-checks news every 60s, email every 2 min, deadlines every 90s
    return () => clearInterval(t);
  }, []);
  if (!S)
    return (
      <div className="card">
        <div className="skel" />
        <div className="skel" />
        <div className="skel" />
      </div>
    );
  if (S.offline)
    return (
      <div className="card empty-state" style={{ padding: 40 }}>
        <div className="orb">!</div>
        <b>Server offline</b>
        <div className="dim">
          Is the dashboard running on the PC? Start it with <span className="mono">dash serve</span>.
        </div>
      </div>
    );

  const now = new Date();
  const tasks = S.tasks || [];
  const groups = { Overdue: [], Today: [], Upcoming: [], Anytime: [] };
  tasks.forEach((t) => {
    const d = due(t.due);
    (!d
      ? groups.Anytime
      : d < now
        ? groups.Overdue
        : label(t.due).startsWith("today")
          ? groups.Today
          : groups.Upcoming
    ).push(t);
  });
  const next = tasks
    .map((t) => ({ t, d: due(t.due) }))
    .filter((x) => x.d && x.d >= now)
    .sort((a, b) => a.d - b.d)[0];
  const left = (d) => {
    const h = (d - now) / 36e5;
    return h < 1 ? `${Math.max(1, Math.round(h * 60))}m` : h < 48 ? `${Math.round(h)}h` : `${Math.round(h / 24)}d`;
  };

  const refresh = async (e) => {
    e.preventDefault();
    setRefreshing(true);
    try {
      await api("/api/refresh", "POST", {});
    } catch {}
    setTimeout(() => {
      load();
      setRefreshing(false);
    }, 6000);
  };
  // Ask for a fresh brief, then poll until the new one lands (usually 10-30s)
  const regenerate = async () => {
    setRegen(true);
    const before = S.brief?.at;
    try {
      await api("/api/refresh", "POST", { brief: true });
    } catch {}
    for (let i = 0; i < 30; i++) {
      await new Promise((r) => setTimeout(r, 3000));
      const snap = await api("/api/snapshot").catch(() => null);
      if (snap && snap.brief?.at !== before) {
        setS(snap);
        break;
      }
    }
    setRegen(false);
  };

  const CARD = {
    // ideas live inside the brief; if there's no brief yet they get their own card
    brief: () =>
      S.brief?.text ? (
        <Brief
          brief={S.brief}
          S={S}
          onRegenerate={regenerate}
          regenerating={regen}
          priorities={prefs.hidden.includes("tasks")}
        >
          <Ideas reload={load} embedded tasks={S.tasks || []} skip={finishedTitles(S.brief.text, S.tasks || [])} />
        </Brief>
      ) : (
        <Ideas reload={load} tasks={S.tasks || []} />
      ),
    tasks: () => <Tasks S={S} reload={load} />,
    calendar: () => (
      <section className="card">
        <h2>
          <span className="ic">◷</span>Calendar
        </h2>
        {!S.calendar?.length && (
          <div className="empty">{S.errors?.calendar ? "Not connected" : "Nothing scheduled"}</div>
        )}
        {(S.calendar || []).map((e, i) => (
          <div className="task" key={i}>
            <span className="sq" style={{ background: "var(--blue)" }} />
            <div className="t">
              <a href={e.url} target="_blank" rel="noreferrer">
                {e.title}
              </a>
              <div className="s">
                <span className="due">{label(e.due)}</span>
              </div>
            </div>
          </div>
        ))}
      </section>
    ),
    email: () => <Email S={S} reload={load} />,
    news: () => <Headlines S={S} />,
    alerts: () => <Alerts />,
    notes: () => <Notes />,
    now: () => <Now S={S} reload={load} />,
    inbox: () => <Decisions />,
    agent: () => (
      <Agent
        data={ap}
        reload={() => {
          loadAp();
          load();
        }}
      />
    ),
  };
  const down = Object.keys(S.errors || {});
  const footer = (
    <>
      Updated {S.updated ? new Date(S.updated).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "—"} ·{" "}
      <a href="#" onClick={refresh}>
        {refreshing ? "refreshing…" : "refresh"}
      </a>
      {!!down.length && (
        <span className="errs" title={down.map((k) => `${k}: ${S.errors[k]}`).join(" | ")}>
          {" "}
          · <a href="#settings">not connected: {down.join(", ")}</a>
        </span>
      )}
    </>
  );
  const blank = setup && !setup.ical && !setup.notion && !setup.google && !tasks.length; // a new install

  return (
    <>
      {prefs.stats && (
        <div className="stats">
          <div className="stat">
            <div className="k">Open</div>
            <div className="v">{tasks.length}</div>
          </div>
          <div className="stat">
            <div className="k">Due today</div>
            <div className="v">{groups.Today.length}</div>
          </div>
          <div className={`stat ${groups.Overdue.length ? "alert" : ""}`}>
            <div className="k">Overdue</div>
            <div className="v">{groups.Overdue.length}</div>
          </div>
          <div className="stat" title={next ? `${next.t.title}, due ${next.d.toLocaleString()}` : ""}>
            <div className="k">Next deadline</div>
            <div className="v">{next ? left(next.d) : "—"}</div>
          </div>
        </div>
      )}
      {blank && (
        <div className="card td-new">
          <span>Connect a calendar, Notion or your portfolio to fill this page.</span>
          <a className="btn sm acc" href="#settings">
            Open Settings
          </a>
        </div>
      )}
      <Board
        footer={footer}
        render={(k) => (CARD[k] ? CARD[k]() : null)}
        order={ap?.layout?.order}
        off={ap?.settings?.mode === "quiet" ? ["agent"] : []}
      />
    </>
  );
}
