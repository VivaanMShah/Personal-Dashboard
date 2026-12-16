"use client";
// To do: a 7-day workload strip, course filters, and an agenda grouped by day.
// Carmen/Notion items can be marked "Submitted" (the calendar feed can't tell), with undo.
import { useEffect, useMemo, useRef, useState } from "react";
import { api, due as dueDate } from "../shared/api";
import Timeline from "./Timeline";

// Notion gives "High"/"Low"; your own list (and tasks the autopilot adds) uses 1 = high, 2 = normal.
const prioOf = (t) =>
  typeof t.priority === "number" ? (t.priority === 1 ? "High" : null) : t.priority ? String(t.priority) : null;

const KIND = {
  exam: ["Exam", "✎"],
  quiz: ["Quiz", "?"],
  lab: ["Lab", "⚗"],
  project: ["Project", "◆"],
  homework: ["HW", "✓"],
  reading: ["Reading", "❧"],
  discussion: ["Discussion", "✉"],
  assignment: ["Assignment", "•"],
};
// "ENGR 1281.01H AU2026 (4746)" -> "ENGR 1281.01H"
export const shortCourse = (c) => (c || "").replace(/\s+(AU|SP|SU|FA|WI)\d{4}.*$/, "");
export function courseColor(name) {
  let h = 7;
  for (const c of name || "") h = (h * 33 + c.charCodeAt(0)) % 360;
  return `hsl(${h} 62% 52%)`;
}
const dayKey = (d) => d.toDateString();
const SOURCE_NAME = { carmen: "Carmen", notion: "Notion", calendar: "Calendar", google: "Calendar" };
const courseName = (t) => shortCourse(t.course) || SOURCE_NAME[t.source] || t.source;
const label = (t) => (t.source === "mine" ? "Mine" : courseName(t));

function countdown(d, now) {
  const ms = d - now;
  const late = ms < 0;
  const a = Math.abs(ms) / 36e5;
  const txt =
    a < 1 ? `${Math.max(1, Math.round(Math.abs(ms) / 6e4))}m` : a < 24 ? `${Math.round(a)}h` : `${Math.round(a / 24)}d`;
  return late ? `${txt} late` : `in ${txt}`;
}

function groupName(d, now) {
  if (!d) return "No date";
  const today = new Date(now);
  today.setHours(0, 0, 0, 0);
  const day = new Date(d);
  day.setHours(0, 0, 0, 0);
  const diff = Math.round((day - today) / 864e5);
  if (d < now) return "Overdue";
  if (diff === 0) return "Today";
  if (diff === 1) return "Tomorrow";
  if (diff < 7) return d.toLocaleDateString([], { weekday: "long", month: "short", day: "numeric" });
  return "Later";
}

export default function Tasks({ S, reload }) {
  const [title, setTitle] = useState("");
  const [when, setWhen] = useState("");
  const [showAll, setShowAll] = useState(false);
  const [toast, setToast] = useState(null); // {text, undo}
  const [notion, setNotion] = useState(null); // {enabled, priorities, types}
  const [prio, setPrio] = useState("");
  const [ttype, setTtype] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [notYet, setNotYet] = useState(() => new Set()); // past-due items you said you haven't handed in
  const [hiding, setHiding] = useState(new Set());
  const [now, setNow] = useState(() => new Date());
  const timer = useRef(null);
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 60000);
    return () => clearInterval(t);
  }, []);
  useEffect(() => {
    try {
      setNotYet(new Set(JSON.parse(localStorage.getItem("not-yet") || "[]")));
    } catch {}
    api("/api/notion/meta")
      .then(setNotion)
      .catch(() => setNotion({ enabled: false }));
  }, []);
  const toNotion = !!notion?.enabled; // new tasks always go to Notion (local list only if Notion isn't connected)

  const tasks = (S.tasks || []).filter((t) => !hiding.has(t.key || `mine-${t.id}`));
  // deadlines that just passed on Carmen/Notion: ask once whether it's handed in (Canvas won't tell us)
  const isAsk = (t) => {
    const d = dueDate(t.due);
    return t.source !== "mine" && t.key && d && d < now && now - d < 3 * 864e5 && !notYet.has(t.key);
  };
  const ask = tasks.filter(isAsk);
  const shown = tasks.filter((t) => !isAsk(t));
  // short list: overdue + the next 3 days (max 5); the timeline shows the rest
  const near = shown.filter((t) => {
    const d = dueDate(t.due);
    return d && d - now < 3 * 864e5;
  });
  const later = shown.filter((t) => {
    const d = dueDate(t.due);
    return d && d - now >= 3 * 864e5;
  });
  const compact = [...near, ...later.slice(0, Math.max(0, 3 - near.length))].slice(0, 5); // at least the next 3, at most 5
  const visible = showAll ? shown : compact;
  const sayNotYet = (t) =>
    setNotYet((s) => {
      const n = new Set(s).add(t.key);
      try {
        localStorage.setItem("not-yet", JSON.stringify([...n].slice(-200)));
      } catch {}
      return n;
    });

  const groups = [];
  for (const t of visible) {
    const g = groupName(dueDate(t.due), now);
    let grp = groups.find((x) => x.name === g);
    if (!grp) groups.push((grp = { name: g, items: [] }));
    grp.items.push(t);
  }
  const rank = (n) => (n === "Overdue" ? 0 : n === "No date" ? 3 : n === "Later" ? 2 : 1);
  groups.sort((a, b) => rank(a.name) - rank(b.name)); // day groups keep date order from the server sort

  const flash = (text, undo) => {
    clearTimeout(timer.current);
    setToast({ text, undo });
    timer.current = setTimeout(() => setToast(null), 6000);
  };
  const hide = (k) => setHiding((h) => new Set(h).add(k));
  const unhide = (k) =>
    setHiding((h) => {
      const n = new Set(h);
      n.delete(k);
      return n;
    });

  const add = async (e) => {
    e.preventDefault();
    if (!title.trim() || busy) return;
    setBusy(true);
    setErr("");
    try {
      if (toNotion) {
        await api("/api/notion/tasks", "POST", {
          title,
          due: when || null,
          priority: prio || null,
          type: ttype || null,
        });
        flash(`Added to Notion: ${title}`, null);
      } else {
        await api("/api/tasks", "POST", { title, due: when || null });
      }
      setTitle("");
      setWhen("");
      reload();
    } catch (x) {
      setErr(String(x.message || x));
    } finally {
      setBusy(false);
    }
  };
  const notionDone = async (t) => {
    hide(t.key);
    try {
      await api(`/api/notion/tasks/${t.id}/status`, "POST", {});
      flash(`Done in Notion: ${t.title}`, async () => {
        await api(`/api/notion/tasks/${t.id}/status`, "POST", { status: t.status || null });
        unhide(t.key);
        reload();
      });
      reload();
    } catch (x) {
      unhide(t.key);
      flash(`Couldn't update Notion: ${String(x.message || x).slice(0, 120)}`, null);
    }
  };
  const done = async (t) => {
    const k = `mine-${t.id}`;
    hide(k);
    await api(`/api/tasks/${t.id}/done`, "POST");
    flash(`Done: ${t.title}`, async () => {
      await api(`/api/tasks/${t.id}/undo`, "POST");
      unhide(k);
      reload();
    });
    reload();
  };
  const submitted = async (t) => {
    hide(t.key);
    await api("/api/tasks/dismiss", "POST", { key: t.key, title: t.title });
    flash(`Marked submitted: ${t.title}`, async () => {
      await api("/api/tasks/undismiss", "POST", { key: t.key });
      unhide(t.key);
      reload();
    });
    reload();
  };
  const del = async (t) => {
    if (confirm(`Delete "${t.title}"?`)) {
      await api(`/api/tasks/${t.id}`, "DELETE");
      reload();
    }
  };

  const overdue = tasks.filter((t) => {
    const d = dueDate(t.due);
    return d && d < now;
  }).length;

  return (
    <section className="card tk">
      <h2>
        <span className="ic">✓</span>To do
        {!!overdue && (
          <span className="r">
            <span className="tk-late">{overdue} overdue</span>
          </span>
        )}
      </h2>

      <Timeline
        tasks={tasks}
        now={now}
        laneOf={label}
        colorOf={(n) => (n === "Mine" ? "var(--acc)" : courseColor(n))}
        kindIcon={(t) =>
          (KIND[t.kind] || (t.source === "mine" ? ["", "○"] : t.source === "notion" ? ["", "◇"] : KIND.assignment))[1]
        }
        onOpen={(t) => t.url && window.open(t.url, "_blank", "noreferrer")}
        meta={notion}
        onChanged={reload}
      />

      <form onSubmit={add} className={`tk-add ${toNotion ? "to-notion" : ""}`}>
        {toNotion && (
          <span className="tk-nlogo big" title="Adds to your Notion Tasks List">
            N
          </span>
        )}
        <input
          className="input tk-tin"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder={toNotion ? "Add to Notion…" : "Add a task…"}
        />
        <input
          className="input tk-when"
          type="datetime-local"
          value={when}
          onChange={(e) => setWhen(e.target.value)}
          title="Due (optional)"
        />
        <button className="btn acc" disabled={!title.trim() || busy}>
          {busy ? <span className="spin" /> : "Add"}
        </button>
        {toNotion && !!title.trim() && (
          <div className="tk-nopts">
            {!!notion.priorities?.length && (
              <select className="input" value={prio} onChange={(e) => setPrio(e.target.value)} aria-label="Priority">
                <option value="">Priority</option>
                {notion.priorities.map((p) => (
                  <option key={p}>{p}</option>
                ))}
              </select>
            )}
            {!!notion.types?.length && (
              <select className="input" value={ttype} onChange={(e) => setTtype(e.target.value)} aria-label="Task type">
                <option value="">Type</option>
                {notion.types.map((p) => (
                  <option key={p}>{p}</option>
                ))}
              </select>
            )}
          </div>
        )}
        {err && <div className="tk-err">{err}</div>}
      </form>

      {!!ask.length && (
        <div className="tk-ask" role="group" aria-label="Did you hand these in?">
          <div className="tk-ask-h">
            <span className="tk-ask-ic">?</span>
            {ask.some((t) => t.source === "carmen")
              ? `Did you hand ${ask.length > 1 ? "these" : "this"} in?`
              : `Did you finish ${ask.length > 1 ? "these" : "this"}?`}
          </div>
          {ask.map((t) => {
            const d = dueDate(t.due);
            const notion = t.source === "notion";
            return (
              <div className="tk-ask-row" key={t.key} style={{ "--c": courseColor(courseName(t)) }}>
                <div className="tk-main">
                  <div className="tk-title">
                    {t.url ? (
                      <a href={t.url} target="_blank" rel="noreferrer">
                        {t.title}
                      </a>
                    ) : (
                      t.title
                    )}
                  </div>
                  <div className="tk-meta">
                    <span className="due late">{countdown(d, now)}</span>
                  </div>
                </div>
                <div className="tk-ask-b">
                  <button className="btn sm acc" onClick={() => (notion && t.id ? notionDone(t) : submitted(t))}>
                    {notion ? "✓ Done" : "✓ Submitted"}
                  </button>
                  <button className="btn sm" onClick={() => sayNotYet(t)} title="Keep it on the list as overdue">
                    Not yet
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {groups.map((g) => (
        <div key={g.name} className="tk-group">
          <div className={`grp ${g.name === "Overdue" ? "late" : ""}`}>
            {g.name} <span className="n">{g.items.length}</span>
          </div>
          {g.items.map((t) => {
            const d = dueDate(t.due);
            const late = d && d < now;
            const soon = d && !late && d - now < 864e5;
            const [kname, kicon] = KIND[t.kind] || (t.source === "mine" ? ["Task", "○"] : KIND.assignment);
            const color = t.source === "mine" ? "var(--acc)" : courseColor(courseName(t));
            return (
              <div
                className={`tk-item ${late ? "late" : soon ? "soon" : ""} ${t.kind === "exam" ? "exam" : ""}`}
                key={t.key || `mine-${t.id}`}
                style={{ "--c": color }}
              >
                {t.source === "mine" ? (
                  <button className="chk" title="Mark done" onClick={() => done(t)} />
                ) : t.source === "notion" && t.id ? (
                  <button className="chk notion" title="Mark Done in Notion" onClick={() => notionDone(t)} />
                ) : (
                  <span className="tk-kind" title={kname}>
                    {kicon}
                  </span>
                )}
                <div className="tk-main">
                  <div className="tk-title">
                    {t.url ? (
                      <a href={t.url} target="_blank" rel="noreferrer">
                        {t.title}
                      </a>
                    ) : (
                      t.title
                    )}
                    {t.kind === "exam" && <span className="tk-badge exam">Exam</span>}
                    {t.missing && <span className="tk-badge bad">Missing</span>}
                    {prioOf(t) && <span className={`tk-badge prio-${prioOf(t).toLowerCase()}`}>{prioOf(t)}</span>}
                  </div>
                  <div className="tk-meta">
                    {d && (
                      <span className={`due ${late ? "late" : soon ? "soon" : ""}`}>
                        {d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}
                        {g.name === "Later" && ` · ${d.toLocaleDateString([], { month: "short", day: "numeric" })}`}
                        <span className="tk-cd">{countdown(d, now)}</span>
                      </span>
                    )}
                    {t.source !== "mine" && (
                      <span className="tk-course">
                        <i style={{ background: color }} />
                        {courseName(t)}
                      </span>
                    )}
                  </div>
                </div>
                {t.source === "mine" ? (
                  <button className="x" title="Delete" onClick={() => del(t)}>
                    ✕
                  </button>
                ) : (
                  t.key &&
                  t.source !== "notion" && (
                    <button className="tk-sub" onClick={() => submitted(t)} title="Hide it: you've handed this in">
                      ✓ Submitted
                    </button>
                  )
                )}
              </div>
            );
          })}
        </div>
      ))}
      {!shown.length && <div className="empty">All clear.</div>}
      {shown.length > compact.length && (
        <button className="tk-more" onClick={() => setShowAll((v) => !v)}>
          {showAll ? "Less" : `All ${shown.length}`}
        </button>
      )}

      {toast && (
        <div className="toast" role="status">
          <span>{toast.text}</span>
          {toast.undo && (
            <button
              onClick={() => {
                clearTimeout(timer.current);
                setToast(null);
                toast.undo();
              }}
            >
              Undo
            </button>
          )}
        </div>
      )}
    </section>
  );
}
