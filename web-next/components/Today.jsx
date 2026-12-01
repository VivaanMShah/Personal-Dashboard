"use client";
import { useEffect, useState } from "react";
import { api, due, label, fmtDate } from "./api";
import Alerts from "./Alerts";

export default function Today() {
  const [S, setS] = useState(null);
  const [sugg, setSugg] = useState(null);
  const [suggErr, setSuggErr] = useState("");
  const [title, setTitle] = useState("");
  const [news, setNews] = useState("news_market");

  const load = () => api("/api/snapshot").then(setS).catch(() => setS({ offline: true }));
  const loadSugg = (force) => {
    setSugg(null);
    setSuggErr("");
    api(`/api/suggestions${force ? "?force=true" : ""}`).then(setSugg).catch((e) => setSuggErr(e.message));
  };
  useEffect(() => {
    load();
    loadSugg(false);
    const t = setInterval(load, 60000);
    return () => clearInterval(t);
  }, []);

  if (!S) return <div className="card dim">Loading…</div>;
  if (S.offline) return <div className="card">Server offline. Is the dashboard running on the PC?</div>;

  const now = new Date();
  const groups = { Overdue: [], Today: [], Upcoming: [], Anytime: [] };
  (S.tasks || []).forEach((t) => {
    const d = due(t.due);
    (!d ? groups.Anytime : d < now ? groups.Overdue : label(t.due).startsWith("today") ? groups.Today : groups.Upcoming).push(t);
  });
  const mk = [...(S.market || []), ...(S.watchlist || [])];

  const add = async (e) => {
    e.preventDefault();
    if (!title.trim()) return;
    await api("/api/tasks", "POST", { title });
    setTitle("");
    load();
  };
  const done = async (id) => { await api(`/api/tasks/${id}/done`, "POST"); load(); };
  const del = async (id) => { if (confirm("Delete this task?")) { await api(`/api/tasks/${id}`, "DELETE"); load(); } };
  const accept = async (i) => {
    try {
      const r = await api("/api/action", "POST", sugg.items[i].action);
      setSugg({ ...sugg, items: sugg.items.map((x, j) => (j === i ? { ...x, done: r.done } : x)) });
      load();
    } catch (e) { alert(e.message); }
  };

  return (
    <div className="grid">
      <div>
        {S.brief?.text && (
          <section className="card" style={{ background: "var(--acc)", color: "#111" }}>
            <h2>Brief <span className="r" style={{ color: "#333" }}>{new Date(S.brief.at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}</span></h2>
            <div className="brief">{S.brief.text}</div>
          </section>
        )}

        <section className="card">
          <h2>Ideas for right now <span className="r"><button className="btn sm" onClick={() => loadSugg(true)}>New ideas</button></span></h2>
          {suggErr && <div className="empty">Claude unavailable: {suggErr}</div>}
          {!sugg && !suggErr && <div className="empty">Thinking… (about 30 seconds)</div>}
          {sugg?.items?.map((it, i) => (
            <div className="sugg" key={i}>
              <p>{it.done ? <b className="ok-t">✓ {it.done}</b> : it.text}</p>
              {it.action && !it.done && <button className="btn sm acc" onClick={() => accept(i)}>Do it</button>}
            </div>
          ))}
        </section>

        <section className="card">
          <h2>To do <span className="r">{(S.tasks || []).length} open · {S.done_today || 0} done today</span></h2>
          <form onSubmit={add} style={{ display: "flex", gap: 8, marginBottom: 4 }}>
            <input className="input" style={{ flex: 1 }} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Add a task" />
            <button className="btn acc">Add</button>
          </form>
          {Object.entries(groups).filter(([, v]) => v.length).map(([k, v]) => (
            <div key={k}>
              <div className={`grp ${k === "Overdue" ? "late" : ""}`}>{k} · {v.length}</div>
              {v.map((t) => (
                <div className="task" key={`${t.source}-${t.id || t.title}-${t.due}`}>
                  {t.source === "mine" ? <button className="chk" title="Done" onClick={() => done(t.id)} /> : <span className="sq" style={{ background: t.source === "carmen" ? "var(--hot)" : "var(--blue)" }} />}
                  <div className="t">
                    {t.url ? <a href={t.url} target="_blank">{t.title}</a> : t.title}
                    <div className="s">{[label(t.due), t.course || (t.source !== "mine" ? t.source : "")].filter(Boolean).join(" · ")}</div>
                  </div>
                  {t.source === "mine" && <button className="x" onClick={() => del(t.id)}>✕</button>}
                </div>
              ))}
            </div>
          ))}
          {!(S.tasks || []).length && <div className="empty">Nothing on your list.</div>}
        </section>

        {!!S.calendar?.length && (
          <section className="card"><h2>Calendar</h2>
            {S.calendar.map((e, i) => <div className="task" key={i}><div className="t"><a href={e.url} target="_blank">{e.title}</a><div className="s">{label(e.due)}</div></div></div>)}
          </section>
        )}
        {!!S.email?.length && (
          <section className="card"><h2>Email</h2>
            {S.email.map((m, i) => <div className="task" key={i}><div className="t"><b>{m.from}</b> · {m.title}<div className="s">{m.snippet}</div></div></div>)}
          </section>
        )}
      </div>

      <div>
        <Alerts />
        <section className="card">
          <h2>Markets <span className="r">{mk[0]?.asof ? "as of " + fmtDate(mk[0].asof + "T12:00") : ""}</span></h2>
          <div className="mk">
            {mk.map((q) => [
              <span key={q.symbol + "n"}>{q.name}</span>,
              <span key={q.symbol + "p"}>{q.price.toLocaleString()}</span>,
              <span key={q.symbol + "c"} className={q.change_pct >= 0 ? "up" : "down"}>{q.change_pct >= 0 ? "+" : ""}{q.change_pct.toFixed(2)}%</span>,
            ])}
          </div>
        </section>
        <section className="card">
          <h2>Headlines
            <span className="r" style={{ display: "flex", gap: 6 }}>
              {[["news_market", "Markets"], ["news_world", "World"]].map(([k, l]) => (
                <button key={k} className={`btn sm ${news === k ? "acc" : ""}`} onClick={() => setNews(k)}>{l}</button>
              ))}
            </span>
          </h2>
          <div className="news">
            {(S[news] || []).slice(0, 10).map((n, i) => <a key={i} href={n.url} target="_blank">{n.title} <span className="dim">· {n.source}</span></a>)}
          </div>
        </section>
        <div className="dim" style={{ textAlign: "center" }}>
          Updated {S.updated ? new Date(S.updated).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "—"} ·{" "}
          <a href="#" onClick={(e) => { e.preventDefault(); api("/api/refresh", "POST", {}).then(() => setTimeout(load, 5000)); }}>refresh</a>
        </div>
      </div>
    </div>
  );
}
