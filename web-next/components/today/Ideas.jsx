"use client";
// Ideas: written by your local model, only when you ask for them. Today's stay up until tomorrow.
// Each idea has a kind, a short title, the why, and (often) a one-click action with a preview of what it does.
import { useEffect, useState } from "react";
import { api } from "../shared/api";

const KIND = {
  next: { label: "Next up", icon: "▶", color: "var(--acc)" },
  plan: { label: "Plan", icon: "◷", color: "var(--blue)" },
  risk: { label: "Heads up", icon: "!", color: "var(--hot)" },
  habit: { label: "Habit", icon: "↻", color: "var(--up)" },
  market: { label: "Market", icon: "↗", color: "var(--warn)" },
};
const HIDE_KEY = "ideas-hidden";

function when(due) {
  if (!due) return "no due date";
  const d = new Date(due.length <= 10 ? due + "T23:59" : due);
  if (isNaN(d)) return due;
  return d.toLocaleString([], { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

function preview(a) {
  if (a.type === "add_task")
    return (
      <>
        Adds <b>“{a.title}”</b> · {when(a.due)}
        {a.priority === 1 ? " · high priority" : ""}
      </>
    );
  if (a.type === "reschedule")
    return (
      <>
        Moves task #{a.id} to {when(a.due)}
      </>
    );
  if (a.type === "complete_task") return <>Marks task #{a.id} done</>;
  return null;
}

function ago(at) {
  const m = Math.round((Date.now() - new Date(at)) / 6e4);
  return m < 1 ? "just now" : m < 60 ? `${m}m ago` : `${Math.round(m / 60)}h ago`;
}

export default function Ideas({ reload, embedded = false, skip = [], tasks }) {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [hidden, setHidden] = useState(new Set());
  const [doing, setDoing] = useState(-1);

  const load = (force) => {
    setBusy(true);
    setErr("");
    if (force) setData(null);
    return api(`/api/suggestions${force ? "?force=true" : ""}`)
      .then((d) => {
        setData(d);
        // a fresh set of ideas starts with nothing hidden
        try {
          const saved = JSON.parse(localStorage.getItem(HIDE_KEY) || "{}");
          setHidden(new Set(saved.at === d.at ? saved.texts : []));
        } catch {}
      })
      .catch((e) => setErr(e.message))
      .finally(() => setBusy(false));
  };
  useEffect(() => {
    load(false);
  }, []);

  const hide = (text) =>
    setHidden((h) => {
      const n = new Set(h).add(text);
      try {
        localStorage.setItem(HIDE_KEY, JSON.stringify({ at: data?.at, texts: [...n] }));
      } catch {}
      return n;
    });
  const accept = async (i) => {
    setDoing(i);
    try {
      const r = await api("/api/action", "POST", data.items[i].action);
      setData({ ...data, items: data.items.map((x, j) => (j === i ? { ...x, done: r.done } : x)) });
      reload();
    } catch (e) {
      alert(e.message);
    } finally {
      setDoing(-1);
    }
  };

  // ideas about work you've already finished aren't useful any more
  const gone = (a) =>
    !!tasks &&
    ["reschedule", "complete_task"].includes(a?.type) &&
    !tasks.some((t) => t.source === "mine" && t.id === a.id);
  const stale = (it) =>
    !it.done &&
    (gone(it.action) ||
      skip.some((t) => t && [it.title, it.text, it.action?.title].some((x) => (x || "").includes(t))));
  const items = (data?.items || []).map((it, i) => ({ ...it, i })).filter((it) => !hidden.has(it.text) && !stale(it));
  const src = data?.source;

  const Wrap = embedded ? "div" : "section";
  const H = embedded ? "div" : "h2";
  return (
    <Wrap className={embedded ? "bf-sec bf-ideas ideas" : "card ideas"}>
      <H className={embedded ? "bf-h" : undefined}>
        <span className={embedded ? "bf-ic" : "ic"}>⚡</span>Ideas
        <span className="r" title={src ? `${src.model}${data?.at ? ` · ${ago(data.at)}` : ""}` : ""}>
          <button className="btn sm" onClick={() => load(true)} disabled={busy}>
            {busy ? <span className="spin" /> : data?.at ? "New ideas" : "Get ideas"}
          </button>
        </span>
      </H>

      {err && <div className="empty">Couldn't get ideas: {err}</div>}
      {busy && !data && (
        <div className="idea-loading">
          {[0, 1, 2].map((k) => (
            <div key={k} className="skel" style={{ height: 64 }} />
          ))}
        </div>
      )}

      <div className="idea-list">
        {items.slice(0, 3).map((it) => {
          const k = KIND[it.kind] || KIND.next;
          return (
            <div key={it.i} className={`idea ${it.done ? "done" : ""}`} style={{ "--k": k.color }}>
              <span className="idea-ic" title={k.label}>
                {it.done ? "✓" : k.icon}
              </span>
              <div className="idea-b">
                {it.title && <b>{it.title}</b>}
                {!it.done && <p title={it.text}>{it.action ? preview(it.action) || it.text : it.text}</p>}
                {it.done ? (
                  <div className="idea-ok">{it.done}</div>
                ) : (
                  it.action && (
                    <div className="idea-act">
                      <button className="btn sm acc" onClick={() => accept(it.i)} disabled={doing === it.i}>
                        {doing === it.i ? "Adding…" : it.action.type === "add_task" ? "Add task" : "Do it"}
                      </button>
                    </div>
                  )
                )}
              </div>
              {!it.done && (
                <button className="idea-x" onClick={() => hide(it.text)} title="Not useful: hide">
                  ✕
                </button>
              )}
            </div>
          );
        })}
        {data && !items.length && !busy && (data.at || data.note) && (
          <div className="empty">{data.note || "Nothing worth suggesting right now."}</div>
        )}
      </div>
    </Wrap>
  );
}
