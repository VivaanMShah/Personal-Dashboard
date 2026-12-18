"use client";
// Today's cards: a strip on top, then a main and a side column. Cards are as tall as what's in them, so there are no gaps
// and nothing scrolls inside a card. Edit layout (bottom of the page) → drag a card anywhere, ✕ to hide, + to bring one back.
// The arrangement is saved with the rest of the prefs.
import { useEffect, useRef, useState } from "react";
import { JumpBar, Peek } from "../shared/ui";
import { CARDS, DEFAULTS, ZONES, usePrefs } from "../shared/prefs";

// order: the autopilot's ranking of the cards (Today passes it when "agent arranges" is on). It only reorders inside a column;
// your saved layout is untouched, so Edit layout or turning it off brings yours back.
// off: cards with nothing to show right now (the Autopilot feed in quiet mode).
export default function Board({ render, order, off = [], footer }) {
  const { prefs, update } = usePrefs();
  const [edit, setEdit] = useState(false);
  const [drag, setDrag] = useState(null); // id being moved
  const last = useRef("");
  const mine = prefs.widgets.filter((w) => !prefs.hidden.includes(w.id) && !off.includes(w.id));
  const auto = !edit && prefs.agentLayout && order?.length;
  const shown = auto
    ? [...mine.filter((w) => !order.includes(w.id)), ...order.map((k) => mine.find((w) => w.id === k)).filter(Boolean)]
    : mine;
  const zones = ZONES.map((z) => [z, shown.filter((w) => w.col === z)]);
  const hidden = prefs.widgets.filter((w) => prefs.hidden.includes(w.id));

  useEffect(() => {
    if (!edit) return;
    const esc = (e) => e.key === "Escape" && setEdit(false);
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [edit]);

  // Live reorder: over a card, go before or after it depending on which half you're on; over an empty part of a column, go last.
  const startMove = (e, id) => {
    if (!edit || e.button !== 0 || e.target.closest("button, a, input, select, textarea")) return;
    e.preventDefault();
    setDrag(id);
    last.current = "";
    const move = (ev) => {
      const el = document.elementFromPoint(ev.clientX, ev.clientY);
      const over = el?.closest("[data-wid]");
      const col = el?.closest("[data-col]")?.dataset.col;
      const to = over?.dataset.wid;
      if (!col || to === id) return;
      const box = over?.getBoundingClientRect();
      const after = !!box && ev.clientY > box.top + box.height / 2;
      const spot = `${col}|${to}|${after}`;
      if (spot === last.current) return;
      last.current = spot;
      update((p) => {
        const out = p.widgets.filter((w) => w.id !== id);
        const at = to ? out.findIndex((w) => w.id === to) + (after ? 1 : 0) : out.length;
        out.splice(at, 0, { id, col });
        return { widgets: out };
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

  const hide = (id) => update((p) => ({ hidden: [...p.hidden, id] }));
  const show = (id) => update((p) => ({ hidden: p.hidden.filter((x) => x !== id) }));

  return (
    <>
      {edit && (
        <div className="bd-bar">
          <span className="dim s">Drag cards to move them.</span>
          {hidden.map((w) => (
            <button key={w.id} className="btn sm" onClick={() => show(w.id)}>
              + {CARDS[w.id]}
            </button>
          ))}
          <span className="sp" />
          <button className="btn sm" onClick={() => update({ widgets: DEFAULTS.widgets, hidden: [] })}>
            Reset
          </button>
          <button className="btn sm acc" onClick={() => setEdit(false)}>
            Done
          </button>
        </div>
      )}
      <JumpBar items={zones.flatMap(([, ws]) => ws.map((w) => [CARDS[w.id], `[data-wid="${w.id}"]`]))} />
      <div className={`board ${edit ? "editing" : ""}`}>
        {zones
          .filter(([, ws]) => edit || ws.length)
          .map(([z, ws]) => (
            <div key={z} className={`bcol z-${z}`} data-col={z}>
              {ws.map((w) => (
                <div
                  key={w.id}
                  data-wid={w.id}
                  className={`wg ${drag === w.id ? "dragging" : ""}`}
                  onPointerDown={(e) => startMove(e, w.id)}
                >
                  {edit || w.id === "now" || w.id === "notes" ? (
                    render(w.id)
                  ) : (
                    <Peek max={w.id === "agent" || w.id === "tasks" ? 620 : 420}>{render(w.id)}</Peek>
                  )}
                  {edit && (
                    <div className="bd-tag">
                      <span>⠿ {CARDS[w.id]}</span>
                      <button onClick={() => hide(w.id)} title="Hide" aria-label={`Hide ${CARDS[w.id]}`}>
                        ✕
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          ))}
      </div>
      <div className="foot">
        {footer}
        {!edit && (
          <span className="bd-edit">
            {" · "}
            <button
              className="link"
              onClick={() => {
                setEdit(true);
                window.scrollTo({ top: 0, behavior: "smooth" });
              }}
            >
              edit layout
            </button>
          </span>
        )}
      </div>
    </>
  );
}
