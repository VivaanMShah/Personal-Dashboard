"use client";
// Decision inbox: the few things that need your call (emails waiting, overdue tasks, paper ideas, theses, dashboard changes).
// One tap runs the safe action (/api/decisions/{id}); nothing is sent, bought or sold. Data: agent/decisions.py.
import { useEffect, useState } from "react";
import { api, rel } from "../shared/api";

const ICON = { email_reply: "✉", task_stale: "!", idea_opened: "↗", idea_review: "↻", journal: "✎", selfedit: "⚙" };

function ago(at) {
  const m = Math.round((Date.now() - new Date(at)) / 6e4);
  return m < 60 ? `${Math.max(1, m)}m` : m < 1440 ? `${Math.round(m / 60)}h` : `${Math.round(m / 1440)}d`;
}

export default function Decisions() {
  const [d, setD] = useState(null);
  const [busy, setBusy] = useState(null);
  const [done, setDone] = useState(false);
  const [msg, setMsg] = useState({});
  const load = () =>
    api(`/api/decisions?status=${done ? "all" : "open"}&limit=20`)
      .then(setD)
      .catch(() => {});
  useEffect(() => {
    load();
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, [done]);

  const pick = async (x, o) => {
    if (
      x.kind === "selfedit" &&
      o.id === "apply" &&
      !confirm("Apply this change to the dashboard? It rebuilds the page and may restart the server.")
    )
      return;
    setBusy(`${x.id}:${o.id}`);
    try {
      const r = await api(`/api/decisions/${x.id}`, "POST", { option: o.id });
      setMsg((m) => ({ ...m, [x.id]: r.result || r.status }));
      if (x.kind === "journal" && o.id === "write") location.hash = `#heatmap?journal=${x.ctx.symbol}`;
    } catch (e) {
      setMsg((m) => ({ ...m, [x.id]: e.message }));
    }
    setBusy(null);
    load();
  };
  const linkFor = (x) =>
    x.link && /^https?:/.test(x.link) ? x.link : x.link ? rel("/" + x.link.replace(/^\//, "")) : null;

  const items = d?.decisions || [];
  return (
    <section className="card dec">
      <h2>
        <span className="ic">◆</span>Decisions
        {!!d?.open && <span className="pill acc">{d.open}</span>}
        <span className="r">
          <button className="link" onClick={() => setDone(!done)}>
            {done ? "open only" : "history"}
          </button>
        </span>
      </h2>
      {!d && <div className="skel" />}
      {d && !items.length && <div className="empty">Nothing needs your call.</div>}
      {items.map((x) => (
        <div key={x.id} className={`dec-row ${x.status !== "open" ? "closed" : ""}`}>
          <span className="dec-ic">{ICON[x.kind] || "•"}</span>
          <div className="dec-b">
            <div className="dec-t">
              {linkFor(x) ? (
                <a href={linkFor(x)} target={/^https?:/.test(x.link || "") ? "_blank" : undefined} rel="noreferrer">
                  {x.title}
                </a>
              ) : (
                x.title
              )}
              <span className="dim s"> · {ago(x.created)}</span>
            </div>
            <div className="dim s dec-why">{x.why}</div>
            {x.status === "open" ? (
              <div className="dec-o">
                {x.options.map((o) => (
                  <button
                    key={o.id}
                    className={`btn sm ${o.style === "acc" ? "acc" : ""}`}
                    disabled={!!busy}
                    onClick={() => pick(x, o)}
                  >
                    {busy === `${x.id}:${o.id}` ? "…" : o.label}
                  </button>
                ))}
              </div>
            ) : (
              <div className={`s ${x.status === "failed" ? "down" : "dim"}`}>
                {x.status}: {x.result}
              </div>
            )}
            {msg[x.id] && x.status === "open" && <div className="s dim">{msg[x.id]}</div>}
          </div>
        </div>
      ))}
    </section>
  );
}
