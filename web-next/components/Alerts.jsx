"use client";
import { useEffect, useState } from "react";
import { api } from "./api";

const NAMES = { due: "Due < 24h", market: "Watchlist ±3%", calendar: "Event in 15m", routine: "Routines" };

export default function Alerts() {
  const [a, setA] = useState(null);
  const [busy, setBusy] = useState("");
  const load = () => api("/api/alerts").then(setA).catch(() => {});
  useEffect(() => { load(); const t = setInterval(load, 60000); return () => clearInterval(t); }, []);
  const mute = async (kind) => { await api("/api/alerts/mute", "POST", { kind, muted: !a.muted[kind] }); load(); };
  const run = async (path, tag) => { setBusy(tag); try { await api(path, "POST"); } finally { setBusy(""); load(); } };
  if (!a) return null;
  return (
    <section className="card">
      <h2>Alerts <span className="r">
        <button className="btn sm" disabled={!!busy} onClick={() => run("/api/alerts/test", "test")}>{busy === "test" ? "…" : "Test"}</button>
      </span></h2>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 8 }}>
        {Object.keys(NAMES).map((k) => (
          <button key={k} className={`btn sm ${a.muted[k] ? "" : "acc"}`} title={a.muted[k] ? "Muted: click to unmute" : "On: click to mute"}
            onClick={() => mute(k)}>{a.muted[k] ? "🔕" : "🔔"} {NAMES[k]}</button>
        ))}
      </div>
      <div className="s dim" style={{ marginBottom: 6 }}>
        {a.routines.map((r) => (
          <span key={r.name} style={{ marginRight: 10 }}>
            <button className="btn sm" disabled={!!busy} onClick={() => run(`/api/routines/${r.name}/run`, r.name)}>
              {busy === r.name ? "…" : "▶"}</button> {r.name} {r.at} {r.days}
          </span>
        ))}
      </div>
      {!a.phone && <div className="dim s">Phone push is off: set [alerts] ntfy_topic in config.toml.</div>}
      {a.error && <div className="no-t s">{a.error}</div>}
      {!a.history.length ? <div className="empty">No alerts yet.</div> : a.history.slice(0, 8).map((h, i) => (
        <div className="task" key={i}>
          <span className="tier auto">{h.kind}</span>
          <div className="t"><b>{h.title}</b><div className="s" style={{ whiteSpace: "pre-line" }}>{h.message}</div>
            {!!h.errors?.length && <div className="no-t s">{h.errors.join("; ")}</div>}</div>
        </div>
      ))}
    </section>
  );
}
