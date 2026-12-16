"use client";
// Widget board: a 6-column grid you can rearrange. Edit → drag a widget onto another to move it,
// drag the corner to resize, ✕ to hide, + to bring one back. Layout is saved with the rest of the prefs.
import { useEffect, useRef, useState } from "react";
import { JumpBar, Peek } from "../shared/ui";
import { CARDS, COLS, DEFAULTS, usePrefs } from "../shared/prefs";

const ROW = 56; // px per row unit
const GAP = 16;

// order: the autopilot's ranking of the lower cards (Today passes it when "agent arranges" is on). Cards it doesn't rank keep
// their place at the top; your saved layout is untouched, so Edit layout or turning it off brings yours back.
export default function Board({ render, order }) {
  const { prefs, update } = usePrefs();
  const [edit, setEdit] = useState(false);
  const [drag, setDrag] = useState(null); // id being moved
  const grid = useRef(null);
  const last = useRef(null);
  const mine = prefs.widgets.filter((w) => !prefs.hidden.includes(w.id));
  const auto = !edit && prefs.agentLayout && order?.length;
  const shown = auto
    ? [...mine.filter((w) => !order.includes(w.id)), ...order.map((k) => mine.find((w) => w.id === k)).filter(Boolean)]
    : mine;
  const hidden = prefs.widgets.filter((w) => prefs.hidden.includes(w.id));

  useEffect(() => {
    if (!edit) return;
    const esc = (e) => e.key === "Escape" && setEdit(false);
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [edit]);

  const setWidgets = (fn) => update((p) => ({ widgets: fn(p.widgets) }));

  // ---- move: live reorder while the pointer passes over other widgets ----
  const startMove = (e, id) => {
    if (!edit || e.button !== 0 || e.target.closest("button, a, input, select, textarea, .bd-grip")) return;
    e.preventDefault();
    setDrag(id);
    last.current = id;
    const move = (ev) => {
      const el = document.elementFromPoint(ev.clientX, ev.clientY)?.closest("[data-wid]");
      const to = el?.dataset.wid;
      if (!to || to === last.current) return;
      last.current = to;
      if (to === id) return;
      setWidgets((ws) => {
        const from = ws.findIndex((w) => w.id === id);
        const at = ws.findIndex((w) => w.id === to);
        const out = [...ws];
        const [x] = out.splice(from, 1);
        out.splice(at, 0, x);
        return out;
      });
    };
    const up = () => {
      setDrag(null);
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };

  // ---- resize: corner grip snaps to columns / rows ----
  const startResize = (e, w) => {
    e.preventDefault();
    e.stopPropagation();
    const colStep = (grid.current.clientWidth - GAP * (COLS - 1)) / COLS + GAP;
    const rowStep = ROW + GAP;
    const x0 = e.clientX,
      y0 = e.clientY,
      w0 = w.w,
      h0 = w.h;
    const move = (ev) => {
      const nw = Math.min(COLS, Math.max(2, Math.round(w0 + (ev.clientX - x0) / colStep)));
      const nh = Math.min(18, Math.max(3, Math.round(h0 + (ev.clientY - y0) / rowStep)));
      if (nw !== w.w || nh !== w.h) {
        w = { ...w, w: nw, h: nh };
        setWidgets((ws) => ws.map((x) => (x.id === w.id ? { ...x, w: nw, h: nh } : x)));
      }
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };

  const hide = (id) => update((p) => ({ hidden: [...p.hidden, id] }));
  const show = (id) => update((p) => ({ hidden: p.hidden.filter((x) => x !== id) }));

  return (
    <>
      <div className={`bd-bar ${edit ? "on" : ""}`}>
        {edit && (
          <>
            {hidden.map((w) => (
              <button key={w.id} className="btn sm" onClick={() => show(w.id)}>
                + {CARDS[w.id]}
              </button>
            ))}
            <span className="sp" />
            <button className="btn sm" onClick={() => update({ widgets: DEFAULTS.widgets, hidden: [] })}>
              Reset
            </button>
          </>
        )}
        <button className={`btn sm ${edit ? "acc" : ""}`} onClick={() => setEdit((v) => !v)}>
          {edit ? "Done" : "Edit layout"}
        </button>
      </div>
      <JumpBar items={shown.map((w) => [CARDS[w.id], `[data-wid="${w.id}"]`])} />
      <div
        ref={grid}
        className={`board ${edit ? "editing" : ""} ${auto ? "auto" : ""}`}
        style={{ "--row": `${ROW}px`, "--gap": `${GAP}px` }}
      >
        {shown.map((w) => (
          <div
            key={w.id}
            data-wid={w.id}
            className={`wg ${drag === w.id ? "dragging" : ""}`}
            style={{ gridColumn: `span ${w.w}`, gridRow: `span ${w.h}` }}
            onPointerDown={(e) => startMove(e, w.id)}
          >
            {edit || w.id === "now" ? (
              render(w.id)
            ) : (
              <Peek max={w.id === "agent" || w.id === "notes" ? 520 : 420}>{render(w.id)}</Peek>
            )}
            {edit && (
              <>
                <div className="bd-tag">
                  <span>⠿ {CARDS[w.id]}</span>
                  <button onClick={() => hide(w.id)} title="Hide">
                    ✕
                  </button>
                </div>
                <div className="bd-grip" onPointerDown={(e) => startResize(e, w)} title="Resize" />
              </>
            )}
          </div>
        ))}
      </div>
    </>
  );
}
