"use client";
// Autopilot feed: what the dashboard noticed and what it did about it, newest first (agent/autopilot.py, /api/autopilot).
// It wakes on new data, not on a clock. Undo takes back a task or a queued note; ideas wait for Accept.
import { useEffect, useState } from "react";
import { api } from "../shared/api";

const KIND = {
  insight: "Noticed",
  idea: "Idea",
  add_task: "Added task",
  research: "Researching",
  draft_reply: "Drafting",
  notify: "Alerted",
  brief: "Brief",
};

function ago(at) {
  if (!at) return "";
  const m = Math.round((Date.now() - new Date(at)) / 6e4);
  return m < 1 ? "now" : m < 60 ? `${m}m` : m < 1440 ? `${Math.round(m / 60)}h` : `${Math.round(m / 1440)}d`;
}

export function useAutopilot(every = 12000) {
  const [d, setD] = useState(null);
  const load = () =>
    api("/api/autopilot?limit=60")
      .then(setD)
      .catch(() => {});
  useEffect(() => {
    load();
    const t = setInterval(load, every);
    return () => clearInterval(t);
  }, []);
  return [d, load];
}

const jump = (card) =>
  document.querySelector(`[data-wid="${card}"]`)?.scrollIntoView({ behavior: "smooth", block: "start" });

export default function Agent({ data, reload }) {
  const [busy, setBusy] = useState(null);
  const [err, setErr] = useState("");
  const [all, setAll] = useState(false);
  const d = data;

  const act = async (id, what) => {
    setBusy(id + what);
    setErr("");
    try {
      await api(`/api/autopilot/${id}/${what}`, "POST");
    } catch (e) {
      setErr(e.message);
    }
    setBusy(null);
    reload();
  };
  const think = async () => {
    setBusy("think");
    await api("/api/autopilot/think", "POST").catch(() => {});
    setTimeout(() => {
      reload();
      setBusy(null);
    }, 2500);
  };
  const mode = async (m) => {
    await api("/api/autopilot/mode", "POST", { mode: m }).catch((e) => setErr(e.message));
    reload();
  };

  if (!d)
    return (
      <section className="card ap">
        <h2>Autopilot</h2>
        <div className="skel" />
      </section>
    );
  if (!d.settings?.enabled)
    return (
      <section className="card ap">
        <h2>Autopilot</h2>
        <div className="empty">
          Off. Add <span className="mono">[autopilot] enabled = true</span> to config.toml.
        </div>
      </section>
    );

  const feed = (d.feed || []).filter((f) => all || !["dismissed", "undone"].includes(f.status));
  const lt = d.last_think;
  const ideas = feed.filter((f) => f.type === "idea" && f.status === "open");
  const rest = feed.filter((f) => !(f.type === "idea" && f.status === "open")).slice(0, all ? 60 : 14);
  const thinking = d.status?.thinking || busy === "think";

  const Row = (f) => (
    <div key={f.id} className={`ap-row k-${f.type} st-${f.status}`}>
      <span className="ap-k">{KIND[f.type] || f.type}</span>
      <div className="ap-b">
        <div className="ap-t">
          {f.url ? (
            <a href={f.url} target="_blank" rel="noreferrer">
              {f.title}
            </a>
          ) : (
            f.title
          )}
          {f.symbol && <span className="ap-sym">{f.symbol}</span>}
        </div>
        {f.text && <div className="ap-x">{f.text}</div>}
        {f.result && <div className="ap-x dim">→ {f.result}</div>}
        <div className="ap-a">
          <span className="dim">
            {ago(f.at)}
            {f.by === "model" ? " · thought" : ""}
            {f.status !== "done" && f.status !== "open" ? ` · ${f.status}` : ""}
          </span>
          {f.type === "idea" && f.status === "open" && (
            <button className="btn sm acc" disabled={!!busy} onClick={() => act(f.id, "accept")}>
              {f.action ? "Do it" : "Got it"}
            </button>
          )}
          {f.card && (
            <button className="link" onClick={() => jump(f.card)}>
              open
            </button>
          )}
          {f.undo && f.status === "done" && (
            <button className="link" disabled={!!busy} onClick={() => act(f.id, "undo")}>
              undo
            </button>
          )}
          {["done", "open"].includes(f.status) && (
            <button className="link" disabled={!!busy} onClick={() => act(f.id, "dismiss")}>
              dismiss
            </button>
          )}
        </div>
      </div>
    </div>
  );

  return (
    <section className={`card ap ${thinking ? "thinking" : ""}`}>
      <h2>
        Autopilot
        <span className={`ap-pulse ${thinking ? "on" : ""}`} title={thinking ? "Thinking" : "Watching"} />
        <span className="r">
          <span className="seg sm">
            {[
              ["quiet", "Quiet"],
              ["act", "Act"],
              ["suggest", "Suggest"],
            ].map(([k, l]) => (
              <button
                key={k}
                className={d.settings.mode === k ? "on" : ""}
                onClick={() => mode(k)}
                title={
                  {
                    quiet: "Hides this card. You just get a fresh brief when you come back",
                    act: "It does things on its own (all undoable)",
                    suggest: "It only suggests; you accept",
                  }[k]
                }
              >
                {l}
              </button>
            ))}
          </span>
          <button className="btn sm" disabled={thinking} onClick={think}>
            {thinking ? "Thinking…" : "Look now"}
          </button>
        </span>
      </h2>
      <div className="ap-st dim s">
        {thinking
          ? "Reading what changed…"
          : lt
            ? `Last looked ${ago(lt.at)} ago: ${lt.events} change${lt.events === 1 ? "" : "s"} → ${lt.acted} action${lt.acted === 1 ? "" : "s"}`
            : "Watching. It acts when something changes."}
        {d.layout?.why && <> · Today arranged: {d.layout.why}</>}
        {!!d.pending?.length && !thinking && (
          <>
            {" "}
            · {d.pending.length} small change{d.pending.length === 1 ? "" : "s"} waiting
          </>
        )}
        {d.status?.model && d.status.model !== "ok" && <> · rules only (model off)</>}
      </div>
      {err && <div className="down s">{err}</div>}
      <div className="ap-cols">
        {!!ideas.length && (
          <div className="ap-ideas">
            <div className="ap-h">Ideas</div>
            {ideas.slice(0, 6).map(Row)}
          </div>
        )}
        <div className="ap-feed">
          {ideas.length > 0 && <div className="ap-h">What it did</div>}
          {!rest.length && <div className="empty">Nothing yet. It'll speak up when something changes.</div>}
          {rest.map(Row)}
          <button className="link s" onClick={() => setAll(!all)}>
            {all ? "show less" : "show dismissed and older"}
          </button>
        </div>
      </div>
    </section>
  );
}
