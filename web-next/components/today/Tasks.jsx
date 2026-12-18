"use client";
// To do: a quick-add box that understands dates, the list (Next 7 days / All / Done) grouped by day with calendar events in
// place, and the timeline as its own view.
// Notion tasks and your own can be edited or moved; Canvas items can be marked "Submitted" (the feed can't tell), with undo.
import { useEffect, useRef, useState } from "react";
import { api, due as dueDate } from "../shared/api";
import Timeline, { Editor, canEdit, patchTask } from "./Timeline";
import { parseQuick } from "./quickadd";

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
const SOURCE_NAME = { canvas: "Canvas", notion: "Notion", calendar: "Calendar" };
const courseName = (t) => shortCourse(t.course) || t.calendar || SOURCE_NAME[t.source] || t.source;
const label = (t) => (t.source === "mine" ? "Mine" : courseName(t));

function countdown(d, now) {
  const ms = d - now;
  const late = ms < 0;
  const a = Math.abs(ms) / 36e5;
  const txt =
    a < 1 ? `${Math.max(1, Math.round(Math.abs(ms) / 6e4))}m` : a < 24 ? `${Math.round(a)}h` : `${Math.round(a / 24)}d`;
  return late ? `${txt} late` : `in ${txt}`;
}

const localStamp = (d) => {
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
};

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
  const [view, setView] = useState("week"); // week | all | timeline | done
  const [allLate, setAllLate] = useState(false); // overdue shows the latest few until you ask
  const [finished, setFinished] = useState(null); // your own finished tasks, loaded when you open Done
  const [ed, setEd] = useState(null); // {task, x, y}: the open edit box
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
      setView(localStorage.getItem("tk-view") || "week");
    } catch {}
    api("/api/notion/meta")
      .then(setNotion)
      .catch(() => setNotion({ enabled: false }));
  }, []);
  const toNotion = !!notion?.enabled; // new tasks always go to Notion (local list only if Notion isn't connected)

  const tasks = (S.tasks || []).filter((t) => !hiding.has(t.key || `mine-${t.id}`));
  // deadlines that just passed on Canvas/Notion: ask once whether it's handed in (Canvas won't tell us)
  const isAsk = (t) => {
    const d = dueDate(t.due);
    return t.source !== "mine" && t.key && d && d < now && now - d < 3 * 864e5 && !notYet.has(t.key);
  };
  const ask = tasks.filter(isAsk);
  const shown = tasks.filter((t) => !isAsk(t));
  const week = shown.filter((t) => !t.due || dueDate(t.due) - now < 7 * 864e5); // overdue, the next 7 days and undated
  const visible = view === "all" ? shown : week;
  const loadDone = () =>
    api("/api/tasks/done")
      .then((r) => setFinished(r.tasks))
      .catch(() => setFinished([]));
  const pick = (v) => {
    setView(v);
    try {
      localStorage.setItem("tk-view", v === "done" ? "week" : v);
    } catch {}
    if (v === "done") loadDone();
  };
  const sayNotYet = (t) =>
    setNotYet((s) => {
      const n = new Set(s).add(t.key);
      try {
        localStorage.setItem("not-yet", JSON.stringify([...n].slice(-200)));
      } catch {}
      return n;
    });

  // calendar events sit between the tasks of their day
  const events = (S.calendar || [])
    .map((e) => ({ ...e, source: "calendar", key: `cal|${e.title}|${e.due}` }))
    .filter((e) => dueDate(e.due) >= now && (view === "all" || dueDate(e.due) - now < 7 * 864e5));
  const at = (t) => dueDate(t.due)?.getTime() ?? Infinity;
  const rows = [...visible, ...events].sort((a, b) => at(a) - at(b) || 0);
  const groups = [];
  for (const t of rows) {
    const g = groupName(dueDate(t.due), now);
    let grp = groups.find((x) => x.name === g);
    if (!grp) groups.push((grp = { name: g, items: [] }));
    grp.items.push(t);
  }
  const rank = (n) => (n === "Overdue" ? 0 : n === "No date" ? 3 : n === "Later" ? 2 : 1);
  groups.sort((a, b) => rank(a.name) - rank(b.name)); // the days themselves are already in date order
  groups.find((g) => g.name === "Overdue")?.items.reverse(); // latest first: the oldest are the least likely to matter
  const LATE = 3;
  const isList = view === "week" || view === "all";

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

  const q = parseQuick(title, now); // "Essay fri 5pm !" -> title, due, high
  const due = when || q.due;
  const highName = notion?.priorities?.find((p) => /high|urgent/i.test(p));
  const add = async (e) => {
    e.preventDefault();
    if (!q.title || busy) return;
    setBusy(true);
    setErr("");
    try {
      if (toNotion) {
        await api("/api/notion/tasks", "POST", {
          title: q.title,
          due,
          priority: prio || (q.high && highName) || null,
          type: ttype || null,
        });
        flash(`Added to Notion: ${q.title}`, null);
      } else {
        await api("/api/tasks", "POST", { title: q.title, due, priority: q.high ? 1 : 2 });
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
  const tomorrow = async (t) => {
    const d = new Date(now);
    d.setDate(d.getDate() + 1);
    const old = t.due;
    const date = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const at = old && old.length > 10 ? dueDate(old) : null; // keep its time of day
    const time = at ? `T${String(at.getHours()).padStart(2, "0")}:${String(at.getMinutes()).padStart(2, "0")}` : "";
    try {
      await patchTask(t, { due: date + time });
      flash(`Moved to tomorrow: ${t.title}`, async () => {
        await patchTask(t, { due: at ? localStamp(at) : old || null });
        reload();
      });
      reload();
    } catch (x) {
      flash(`Couldn't move it: ${String(x.message || x).slice(0, 120)}`, null);
    }
  };
  const reopen = async (t) => {
    await api(`/api/tasks/${t.id}/undo`, "POST");
    unhide(`mine-${t.id}`);
    loadDone();
    reload();
  };
  const del = async (t) => {
    if (confirm(`Delete "${t.title}"?`)) {
      await api(`/api/tasks/${t.id}`, "DELETE");
      reload();
    }
  };

  const timeline = [...tasks, ...(S.calendar || []).map((e) => ({ ...e, key: `cal|${e.title}|${e.due}` }))];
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
          placeholder={toNotion ? "Add to Notion: Essay draft fri 5pm !" : "Add a task: Essay draft fri 5pm !"}
        />
        {!!title.trim() && (
          <input
            className="input tk-when"
            type="datetime-local"
            value={when}
            onChange={(e) => setWhen(e.target.value)}
            title="Due (optional)"
          />
        )}
        <button className="btn acc" disabled={!q.title || busy}>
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
        {!!title.trim() && (due || q.high) && (
          <div className="tk-read">
            <b>{q.title}</b>
            {due &&
              ` · ${dueDate(due).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })}${
                due.length > 10
                  ? `, ${dueDate(due).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`
                  : ""
              }`}
            {q.high && " · high priority"}
          </div>
        )}
        {err && <div className="tk-err">{err}</div>}
      </form>

      <div className="seg sm tk-views">
        {[
          ["week", `Next 7 days ${week.length}`],
          ["all", `All ${shown.length}`],
          ["timeline", "Timeline"],
          ["done", "Done"],
        ].map(([k, l]) => (
          <button key={k} className={view === k ? "on" : ""} onClick={() => pick(k)}>
            {l}
          </button>
        ))}
      </div>

      {!!ask.length && (
        <div className="tk-ask" role="group" aria-label="Did you hand these in?">
          <div className="tk-ask-h">
            <span className="tk-ask-ic">?</span>
            {ask.some((t) => t.source === "canvas")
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

      {view === "timeline" && (
        <Timeline
          tasks={timeline}
          now={now}
          laneOf={label}
          colorOf={(n) => (n === "Mine" ? "var(--acc)" : courseColor(n))}
          kindIcon={(t) =>
            (KIND[t.kind] ||
              (t.source === "mine"
                ? ["", "○"]
                : t.source === "calendar"
                  ? ["", "◷"]
                  : t.source === "notion"
                    ? ["", "◇"]
                    : KIND.assignment))[1]
          }
          onOpen={(t) => t.url && window.open(t.url, "_blank", "noreferrer")}
          meta={notion}
          onChanged={reload}
        />
      )}

      {isList &&
        groups.map((g) => (
          <div key={g.name} className="tk-group">
            <div className={`grp ${g.name === "Overdue" ? "late" : ""}`}>
              {g.name} <span className="n">{g.items.length}</span>
            </div>
            {(g.name === "Overdue" && !allLate ? g.items.slice(0, LATE) : g.items).map((t) => {
              const d = dueDate(t.due);
              const late = d && d < now;
              const soon = d && !late && d - now < 864e5;
              const [kname, kicon] =
                KIND[t.kind] ||
                (t.source === "mine" ? ["Task", "○"] : t.source === "calendar" ? ["Event", "◷"] : KIND.assignment);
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
                  {canEdit(t) && (
                    <>
                      {d && d - now < 864e5 && (
                        <button className="tk-sub" onClick={() => tomorrow(t)} title="Move to tomorrow">
                          Tomorrow
                        </button>
                      )}
                      <button className="tk-sub" onClick={(e) => setEd({ task: t, x: e.clientX, y: e.clientY })}>
                        Edit
                      </button>
                    </>
                  )}
                  {t.source === "mine" ? (
                    <button className="x" title="Delete" onClick={() => del(t)}>
                      ✕
                    </button>
                  ) : (
                    t.key &&
                    t.source !== "notion" &&
                    t.source !== "calendar" && (
                      <button className="tk-sub" onClick={() => submitted(t)} title="Hide it: you've handed this in">
                        ✓ Submitted
                      </button>
                    )
                  )}
                </div>
              );
            })}
            {g.name === "Overdue" && g.items.length > LATE && (
              <button className="link tk-older" onClick={() => setAllLate(!allLate)}>
                {allLate ? "Show fewer" : `Show ${g.items.length - LATE} older`}
              </button>
            )}
          </div>
        ))}
      {isList && !rows.length && (
        <div className="empty">{shown.length ? "Nothing in the next 7 days." : "All clear."}</div>
      )}
      {view === "done" && (
        <div className="tk-group">
          {finished?.map((t) => (
            <div className="tk-item" key={t.id} style={{ "--c": "var(--line-2)" }}>
              <div className="tk-main">
                <div className="tk-title dim">{t.title}</div>
                <div className="tk-meta">
                  {t.completed &&
                    `Done ${new Date(t.completed).toLocaleDateString([], { month: "short", day: "numeric" })}`}
                </div>
              </div>
              <button className="tk-sub" onClick={() => reopen(t)}>
                Reopen
              </button>
            </div>
          ))}
          {finished && !finished.length && <div className="empty">Nothing finished yet.</div>}
          {toNotion && <div className="empty">Finished Notion tasks are in Notion.</div>}
        </div>
      )}
      {ed && <Editor ed={ed} meta={notion} onClose={() => setEd(null)} onSaved={reload} />}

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
