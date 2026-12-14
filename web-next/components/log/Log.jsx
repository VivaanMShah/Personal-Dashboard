"use client";
// Log tab: the chat agent's tool audit log and its saved memories (facts and notes). Data: /api/chat/log, /api/chat/memory.
import { useEffect, useState } from "react";
import { api } from "../shared/api";

function Memory() {
  const [m, setM] = useState(null);
  const load = () => api("/api/chat/memory").then(setM).catch(() => setM({ facts: [], notes: [] }));
  useEffect(() => { load(); }, []);
  const del = async (kind, id) => { await api(`/api/chat/memory/${kind}/${id}`, "DELETE"); load(); };
  const row = (kind, x) => (
    <div className="task" key={kind + x.id}>
      <span className="tier auto">{kind} #{x.id}</span>
      <div className="t">{x.title ? <b>{x.title}: </b> : null}{x.text}<div className="s">{x.created?.replace("T", " ")}</div></div>
      <button className="x" title="Forget" onClick={() => del(kind, x.id)}>✕</button>
    </div>
  );
  return (
    <section className="card">
      <h2>Assistant memory <span className="r">{m ? `${m.facts.length} facts · ${m.notes.length} notes` : ""}</span></h2>
      {!m ? <div className="empty">Loading…</div> : !m.facts.length && !m.notes.length
        ? <div className="empty">Nothing yet. Tell the assistant in Chat "remember that …".</div>
        : <>{m.facts.map((f) => row("fact", f))}{m.notes.map((n) => row("note", n))}</>}
    </section>
  );
}

export default function Log() {
  const [rows, setRows] = useState(null);
  const load = () => api("/api/chat/log?limit=200").then(setRows).catch(() => setRows([]));
  useEffect(() => { load(); }, []);

  return (
    <>
    <Memory />
    <section className="card">
      <h2>Assistant tool log <span className="r"><button className="btn sm" onClick={load}>Reload</button></span></h2>
      {!rows ? <div className="empty">Loading…</div> : !rows.length ? <div className="empty">No tool calls yet.</div> : (
        <div style={{ overflowX: "auto" }}>
          <table className="log">
            <thead><tr><th>When</th><th>Tool</th><th>Tier</th><th>Decision</th><th>By</th><th>Args</th></tr></thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i}>
                  <td className="mono">{r.ts.replace("T", " ")}</td>
                  <td className="mono">{r.tool}</td>
                  <td><span className={`tier ${r.tier || ""}`}>{r.tier || "?"}</span></td>
                  <td className={r.decision === "approved" ? "ok-t" : "no-t"}>{r.decision}{r.tainted ? " ⚠" : ""}{r.ok === false ? " (failed)" : ""}</td>
                  <td className="dim">{r.by}</td>
                  <td className="args" title={r.result || r.reason || ""}>{JSON.stringify(r.args)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
    </>
  );
}
