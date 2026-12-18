"use client";
// Sideways calendar (like Notion's timeline): days run left to right, one lane per course/source,
// each deadline is a pill on its day.
// Notion tasks and your own are editable right here:
//   drag a pill to another day to move it · click it to edit · click an empty day to add one.
// Canvas assignments and calendar events are read-only (click opens them).
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api, due as dueDate } from "../shared/api";

const ZOOM = { "2w": { w: 64, days: 28, label: "2 weeks" }, month: { w: 34, days: 45, label: "Month" } };
const PILL = 150; // px a pill reserves in its row (text is clipped to this)
const ROW = 30;

const startOfDay = (d) => {
  const x = new Date(d);
  x.setHours(0, 0, 0, 0);
  return x;
};
const pad = (n) => String(n).padStart(2, "0");
const ymd = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const hm = (d) => `${pad(d.getHours())}:${pad(d.getMinutes())}`;
const hasTime = (s) => /T\d{2}:\d{2}/.test(s || "");
/** Notion tasks and your own list can be changed here; Canvas and calendar items can't. */
export const canEdit = (t) => !!t.id && (t.source === "notion" || t.source === "mine");
/** Save changes ({title, due, status, priority, type}) to wherever the task lives. */
export const patchTask = (t, body) =>
  api(t.source === "mine" ? `/api/tasks/${t.id}` : `/api/notion/tasks/${t.id}`, "PATCH", body);

/** Same time of day, new date. Date-only stays date-only. */
function moveDue(due, days) {
  const d = dueDate(due);
  d.setDate(d.getDate() + days);
  return hasTime(due) ? `${ymd(d)}T${hm(d)}` : ymd(d);
}

export function Editor({ ed, meta: notionMeta, onClose, onSaved }) {
  const t = ed.task;
  const local = t ? t.source === "mine" : !notionMeta?.enabled; // your own list: only High or nothing for priority
  const meta = local ? { priorities: ["High"] } : notionMeta;
  const d0 = t?.due ? dueDate(t.due) : ed.day;
  const [f, setF] = useState({
    title: t?.title || "",
    date: d0 ? ymd(d0) : "",
    time: t?.due && hasTime(t.due) ? hm(dueDate(t.due)) : "",
    status: t?.status || "",
    priority: local ? (t?.priority === 1 ? "High" : "") : t?.priority || "",
    type: t?.type || "",
  });
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const box = useRef(null);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));

  useEffect(() => {
    const key = (e) => e.key === "Escape" && onClose();
    const out = (e) => box.current && !box.current.contains(e.target) && onClose();
    window.addEventListener("keydown", key);
    const t0 = setTimeout(() => window.addEventListener("pointerdown", out), 0);
    box.current?.querySelector("input")?.focus();
    return () => {
      window.removeEventListener("keydown", key);
      window.removeEventListener("pointerdown", out);
      clearTimeout(t0);
    };
  }, []); // eslint-disable-line

  const due = f.date ? (f.time ? `${f.date}T${f.time}` : f.date) : null;
  const run = async (tag, fn) => {
    setBusy(tag);
    setErr("");
    try {
      await fn();
      onSaved();
      onClose();
    } catch (e) {
      setErr(String(e.message || e));
      setBusy("");
    }
  };
  const save = (e) => {
    e?.preventDefault();
    if (!f.title.trim()) return setErr("Give it a name");
    if (!t)
      return run("save", () =>
        local
          ? api("/api/tasks", "POST", { title: f.title, due, priority: f.priority ? 1 : 2 })
          : api("/api/notion/tasks", "POST", {
              title: f.title,
              due,
              priority: f.priority || null,
              type: f.type || null,
            }),
      );
    const body = {};
    if (f.title !== t.title) body.title = f.title;
    const oldDue = t.due
      ? hasTime(t.due)
        ? `${ymd(dueDate(t.due))}T${hm(dueDate(t.due))}`
        : t.due.slice(0, 10)
      : null;
    if (due !== oldDue) body.due = due;
    if (f.status && f.status !== t.status) body.status = f.status;
    if (local) {
      if (!!f.priority !== (t.priority === 1)) body.priority = f.priority ? 1 : 2;
    } else if (f.priority !== (t.priority || "")) body.priority = f.priority || null;
    if (f.type !== (t.type || "")) body.type = f.type || null;
    if (!Object.keys(body).length) return onClose();
    return run("save", () => patchTask(t, body));
  };

  // keep the popover on screen
  const W = 320;
  const left = Math.max(8, Math.min(ed.x - W / 2, window.innerWidth - W - 8));
  const top = Math.min(ed.y + 14, window.innerHeight - 380);

  return (
    <form className="tl-ed" ref={box} style={{ left, top, width: W }} onSubmit={save}>
      <div className="tl-ed-h">
        {!local && <span className="tk-nlogo">N</span>}
        {t ? "Edit task" : local ? "New task" : "New Notion task"}
      </div>
      <input className="input tl-ed-title" value={f.title} onChange={set("title")} placeholder="Task name" />
      <div className="tl-ed-grid">
        <label>
          Date
          <input className="input" type="date" value={f.date} onChange={set("date")} />
        </label>
        <label>
          Time
          <input className="input" type="time" value={f.time} onChange={set("time")} disabled={!f.date} />
        </label>
        {t && !!meta?.statuses?.length && (
          <label>
            Status
            <select className="input" value={f.status} onChange={set("status")}>
              {meta.statuses.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </label>
        )}
        {!!meta?.priorities?.length && (
          <label>
            Priority
            <select className="input" value={f.priority} onChange={set("priority")}>
              <option value="">None</option>
              {meta.priorities.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </label>
        )}
        {!!meta?.types?.length && (
          <label className={t ? "" : "wide"}>
            Type
            <select className="input" value={f.type} onChange={set("type")}>
              <option value="">None</option>
              {meta.types.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </label>
        )}
      </div>
      {err && <div className="tk-err">{err}</div>}
      <div className="tl-ed-act">
        {t && (
          <button
            type="button"
            className="btn sm"
            disabled={!!busy}
            onClick={() =>
              run("done", () => api(local ? `/api/tasks/${t.id}/done` : `/api/notion/tasks/${t.id}/status`, "POST", {}))
            }
          >
            {busy === "done" ? "…" : "✓ Done"}
          </button>
        )}
        {t?.url && (
          <a className="btn sm" href={t.url} target="_blank" rel="noreferrer">
            Open in Notion ↗
          </a>
        )}
        <span className="sp" />
        <button type="button" className="btn sm" onClick={onClose}>
          Cancel
        </button>
        <button className="btn sm acc" disabled={!!busy}>
          {busy === "save" ? "Saving…" : t ? "Save" : "Add"}
        </button>
      </div>
    </form>
  );
}

export default function Timeline({ tasks, now, laneOf, colorOf, kindIcon, onOpen, meta, onChanged }) {
  const [zoom, setZoom] = useState("2w");
  const [moved, setMoved] = useState({}); // id -> new due, until the next refresh confirms it
  const [drag, setDrag] = useState(null); // {id, x0, dx}
  const [ed, setEd] = useState(null); // {task?, day?, x, y}
  const [ghost, setGhost] = useState(null); // {lane, day} under the mouse, for "click to add"
  const scroller = useRef(null);
  const home = meta?.enabled ? "Notion" : "Mine"; // where a new task goes
  useEffect(() => {
    try {
      setZoom(localStorage.getItem("tl-zoom") || "2w");
    } catch {}
  }, []);
  useEffect(() => {
    setMoved({});
  }, [tasks]); // fresh data from the server replaces local moves
  const pick = (z) => {
    setZoom(z);
    try {
      localStorage.setItem("tl-zoom", z);
    } catch {}
  };

  const { w: W, days: N } = ZOOM[zoom] || ZOOM["2w"];
  const start = useMemo(() => {
    const s = startOfDay(now);
    s.setDate(s.getDate() - 2);
    return s;
  }, [now.toDateString()]); // eslint-disable-line
  const dayIdx = (d) => Math.round((startOfDay(d) - start) / 864e5);
  const view = useMemo(
    () => tasks.map((t) => (canEdit(t) && moved[t.id] ? { ...t, due: moved[t.id] } : t)),
    [tasks, moved],
  );

  // lanes -> rows: greedy packing so pills in the same lane never overlap
  const lanes = useMemo(() => {
    const m = new Map();
    for (const t of view) {
      const d = dueDate(t.due);
      if (!d) continue;
      const i = dayIdx(d);
      if (i < 0 || i >= N) continue;
      const lane = laneOf(t);
      if (!m.has(lane)) m.set(lane, []);
      m.get(lane).push({ t, d, x: i * W + 4 });
    }
    if (!m.has(home)) m.set(home, []); // always a row to add new tasks into
    const out = [];
    for (const [name, items] of m) {
      items.sort((a, b) => a.d - b.d);
      const rowsEnd = [];
      for (const it of items) {
        let r = rowsEnd.findIndex((end) => end <= it.x);
        if (r < 0) {
          r = rowsEnd.length;
          rowsEnd.push(0);
        }
        rowsEnd[r] = it.x + Math.max(PILL, W) + 4;
        it.row = r;
      }
      out.push({ name, items, rows: Math.max(1, rowsEnd.length), first: items[0]?.d || new Date(8.64e15) });
    }
    return out.sort((a, b) => a.first - b.first);
  }, [view, zoom, start, home]); // eslint-disable-line

  useLayoutEffect(() => {
    if (scroller.current) scroller.current.scrollLeft = Math.max(0, W - 8);
  }, [zoom]);

  // ---- drag one of your tasks to another day ----
  const down = (e, t) => {
    if (!canEdit(t) || e.button !== 0) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    setDrag({ id: t.id, x0: e.clientX, dx: 0 });
  };
  const move = (e) => drag && setDrag((d) => ({ ...d, dx: e.clientX - d.x0 }));
  const up = async (e, t) => {
    if (!drag || drag.id !== t.id) return;
    const days = Math.round(drag.dx / W);
    const wasDrag = Math.abs(drag.dx) > 5;
    setDrag(null);
    if (!wasDrag) return setEd({ task: t, x: e.clientX, y: e.clientY });
    if (!days) return;
    const nd = moveDue(t.due, days);
    setMoved((m) => ({ ...m, [t.id]: nd }));
    try {
      await patchTask(t, { due: nd });
      onChanged?.();
    } catch (x) {
      setMoved((m) => {
        const n = { ...m };
        delete n[t.id];
        return n;
      });
      alert(`Couldn't move it: ${x.message || x}`);
    }
  };

  // ---- click an empty day to add a task ----
  const dayAt = (e) => {
    const r = e.currentTarget.getBoundingClientRect();
    return Math.floor((e.clientX - r.left) / W);
  };
  const rowHover = (e, lane) => {
    if (e.target !== e.currentTarget) return setGhost(null);
    setGhost({ lane, day: dayAt(e) });
  };
  const rowClick = (e) => {
    if (e.target !== e.currentTarget) return;
    const day = new Date(start);
    day.setDate(day.getDate() + dayAt(e));
    setEd({ day, x: e.clientX, y: e.clientY });
  };

  const days = [...Array(N)].map((_, i) => {
    const d = new Date(start);
    d.setDate(d.getDate() + i);
    return d;
  });
  const nowX = ((now - start) / 864e5) * W;

  return (
    <div className="tl">
      <div className="tl-bar">
        <span className="tl-k">Timeline</span>
        <button
          className="btn sm"
          onClick={() => scroller.current?.scrollTo({ left: Math.max(0, W - 8), behavior: "smooth" })}
        >
          Today
        </button>
        <div className="seg sm">
          {Object.entries(ZOOM).map(([k, z]) => (
            <button key={k} className={zoom === k ? "on" : ""} onClick={() => pick(k)}>
              {z.label}
            </button>
          ))}
        </div>
      </div>
      <div className="tl-wrap">
        <div className="tl-lanes" aria-hidden="true">
          <div className="tl-lh" />
          {lanes.map((l) => (
            <div key={l.name} className="tl-ln" style={{ height: l.rows * ROW + 10 }}>
              <i style={{ background: colorOf(l.name) }} />
              {l.name}
            </div>
          ))}
        </div>
        <div className="tl-scroll" ref={scroller}>
          <div className="tl-grid" style={{ width: N * W }}>
            <div className="tl-days">
              {days.map((d, i) => {
                const wk = d.getDay() === 0 || d.getDay() === 6;
                const today = d.toDateString() === now.toDateString();
                return (
                  <div key={i} className={`tl-d ${wk ? "wk" : ""} ${today ? "today" : ""}`} style={{ width: W }}>
                    {(d.getDate() === 1 || i === 0) && (
                      <span className="tl-m">{d.toLocaleDateString([], { month: "short" })}</span>
                    )}
                    <span className="tl-wd">{d.toLocaleDateString([], { weekday: "narrow" })}</span>
                    <b>{d.getDate()}</b>
                  </div>
                );
              })}
            </div>
            <div className="tl-body" onPointerLeave={() => setGhost(null)}>
              <div className="tl-cols">
                {days.map((d, i) => (
                  <div
                    key={i}
                    className={`tl-c ${d.getDay() === 0 || d.getDay() === 6 ? "wk" : ""}`}
                    style={{ width: W }}
                  />
                ))}
              </div>
              <div className="tl-now" style={{ left: nowX }} title="Now" />
              {lanes.map((l) => (
                <div
                  key={l.name}
                  className="tl-row can-add"
                  style={{ height: l.rows * ROW + 10, "--c": colorOf(l.name) }}
                  onPointerMove={(e) => {
                    move(e);
                    rowHover(e, l.name);
                  }}
                  onClick={rowClick}
                >
                  {ghost?.lane === l.name && !drag && (
                    <span className="tl-ghost" style={{ left: ghost.day * W + 4, width: Math.max(W - 8, 26) }}>
                      +
                    </span>
                  )}
                  {l.items.map(({ t, d, x, row }) => {
                    const late = d < now && t.source !== "calendar";
                    const soon = !late && t.source !== "calendar" && d - now < 864e5;
                    const dragging = drag?.id === t.id && t.id;
                    const shift = dragging ? Math.round(drag.dx / W) : 0;
                    return (
                      <button
                        key={t.key || `mine-${t.id}`}
                        className={`tl-p ${late ? "late" : soon ? "soon" : ""} ${t.kind === "exam" ? "exam" : ""} ${canEdit(t) ? "edit" : ""} ${dragging ? "drag" : ""}`}
                        style={{
                          left: x,
                          top: 5 + row * ROW,
                          maxWidth: PILL,
                          transform: dragging ? `translateX(${drag.dx}px)` : undefined,
                        }}
                        title={`${t.title}\n${t.source === "calendar" ? "" : "Due "}${d.toLocaleString([], { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}${canEdit(t) ? "\nDrag to move · click to edit" : ""}`}
                        onPointerDown={(e) => down(e, t)}
                        onPointerMove={move}
                        onPointerUp={(e) => up(e, t)}
                        onPointerCancel={() => setDrag(null)}
                        onClick={(e) => {
                          e.stopPropagation();
                          if (!canEdit(t)) onOpen(t);
                        }}
                      >
                        <span className="tl-ic">{kindIcon(t)}</span>
                        <span className="tl-t">{t.title}</span>
                        {dragging && shift !== 0 && (
                          <span className="tl-shift">
                            {shift > 0 ? "+" : ""}
                            {shift}d
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
      {ed && <Editor ed={ed} meta={meta} onClose={() => setEd(null)} onSaved={() => onChanged?.()} />}
    </div>
  );
}
