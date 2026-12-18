"use client";
// Agent notes: what Hermes wrote on its own (overnight research, earnings previews/recaps, weekly review)
// or when asked here (study plan, weekly review, research). Data: /api/notes, jobs via /api/jobs.
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../shared/api";
import { ago, startJob } from "../shared/api";
import Markdown from "../shared/Markdown";
import { usePhone } from "../shared/ui";

const KIND = {
  research: "Research",
  earnings_preview: "Earnings preview",
  earnings_recap: "Earnings recap",
  weekly: "Weekly review",
  ideas: "Ideas",
  plan: "Week plan",
  draft: "Reply draft",
};

export default function Notes() {
  const [d, setD] = useState(null);
  const [open, setOpen] = useState(null); // full note
  const [sym, setSym] = useState("");
  const [err, setErr] = useState("");
  const [all, setAll] = useState(false);
  const phone = usePhone(); // a note opens in a panel on the right, or full screen on a phone (Back closes it)
  const load = () =>
    api("/api/notes")
      .then(setD)
      .catch(() => {});
  const busy = d?.notes?.some((n) => n.status === "queued" || n.status === "running");
  useEffect(() => {
    load();
    const t = setInterval(load, busy ? 5000 : 60000);
    return () => clearInterval(t);
  }, [busy]);

  const run = async (kind, extra) => {
    setErr("");
    try {
      await startJob(kind, extra);
      setSym("");
      load();
    } catch (x) {
      setErr(x.message);
    }
  };
  const view = async (n) => {
    if (open?.id === n.id) return setOpen(null);
    try {
      setOpen(await api(`/api/notes/${n.id}`));
    } catch {}
  };
  const del = async (n) => {
    if (!confirm(`Delete "${n.title}"?`)) return;
    await api(`/api/notes/${n.id}`, "DELETE").catch(() => {});
    if (open?.id === n.id) setOpen(null);
    load();
  };

  const notes = d?.notes || [];
  // the short list keeps only the latest of each title (a ticker gets researched most nights)
  const shown = all ? notes : notes.filter((n, i) => notes.findIndex((x) => x.title === n.title) === i).slice(0, 5);
  const seenKey = "dash.notesSeen";
  const [seen, setSeen] = useState(() =>
    typeof localStorage === "undefined" ? "" : localStorage.getItem(seenKey) || "",
  );
  const isNew = (n) => n.status === "done" && (n.finished || n.created) > seen;
  const fresh = notes.filter(isNew).length;
  useEffect(() => {
    if (!open) return;
    const k = (e) => e.key === "Escape" && closeSheet();
    addEventListener("keydown", k);
    return () => removeEventListener("keydown", k);
  }, [!!open]);
  useEffect(() => {
    if (!phone || !open) return;
    history.pushState({ sheet: 1 }, "");
    document.body.classList.add("sheet-open");
    const back = () => setOpen(null);
    addEventListener("popstate", back);
    return () => {
      removeEventListener("popstate", back);
      document.body.classList.remove("sheet-open");
    };
  }, [phone, !!open]);
  const closeSheet = () => (history.state?.sheet ? history.back() : setOpen(null));
  const read = (n) => {
    view(n);
    const at = n.finished || n.created;
    if (at > seen) {
      localStorage.setItem(seenKey, at);
      setSeen(at);
    }
  };

  return (
    <section className="card nt">
      <h2>Agent notes{fresh > 0 && <span className="pill acc">{fresh} new</span>}</h2>
      {err && <div className="down s">{err}</div>}
      {!notes.length && (
        <div className="empty">No notes yet. Hermes writes one overnight and before your holdings report.</div>
      )}
      <div className="nt-list">
        {shown.map((n) => (
          <div key={n.id} className={`nt-row ${isNew(n) ? "new" : ""}`}>
            <button className="nt-b" onClick={() => read(n)} disabled={n.status !== "done" && n.status !== "error"}>
              <span className="nt-t">{n.title}</span>
              <span className={`nt-s ${n.status === "error" ? "down" : n.status === "done" ? "dim" : "warn"}`}>
                {n.status === "done"
                  ? ago(n.finished || n.created)
                  : n.status === "error"
                    ? "failed"
                    : n.status === "running"
                      ? "writing…"
                      : "queued"}
              </span>
            </button>
            <button className="link nt-x" onClick={() => del(n)} aria-label="Delete note">
              ✕
            </button>
          </div>
        ))}
      </div>
      <div className="nt-end">
        {(all || notes.length > shown.length) && (
          <button className="link" onClick={() => setAll(!all)}>
            {all ? "Show fewer" : `Show all ${notes.length}`}
          </button>
        )}
        <form
          className="nt-rs"
          onSubmit={(e) => {
            e.preventDefault();
            sym.trim() && run("research", { symbol: sym.trim().toUpperCase() });
          }}
        >
          <input
            value={sym}
            onChange={(e) => setSym(e.target.value)}
            placeholder="Research a ticker…"
            aria-label="Research a ticker"
            maxLength={10}
          />
          <button className="btn sm" disabled={!sym.trim()}>
            Go
          </button>
        </form>
      </div>
      <div className="nt-acts">
        <button
          className="btn sm"
          onClick={() => run("plan")}
          title="Hermes plans your week from tasks, calendar and deadlines"
        >
          Plan my week
        </button>
        <button className="btn sm" onClick={() => run("weekly")} title="Portfolio, ideas and tasks: how the week went">
          Weekly review
        </button>
      </div>
      {open &&
        createPortal(
          <>
            <div className="nt-veil" onClick={closeSheet} />
            <article className="nt-read" role="dialog" aria-modal="true" aria-label={open.title}>
              <div className="sheet-bar">
                <button className="sheet-back" onClick={closeSheet} autoFocus>
                  ‹ Notes
                </button>
              </div>
              <div className="nt-rk">
                {KIND[open.kind] || open.kind} ·{" "}
                {new Date(open.finished || open.created).toLocaleString([], {
                  weekday: "short",
                  month: "short",
                  day: "numeric",
                  hour: "numeric",
                  minute: "2-digit",
                })}
              </div>
              <h3>{open.title}</h3>
              {open.error && <div className="down s">{open.error}</div>}
              <Markdown text={open.text || ""} />
              {open.status === "done" && (
                <div className="dim s nt-foot">
                  Written by Hermes{open.tools?.length ? ` · used ${open.tools.join(", ")}` : ""}. Not financial advice.
                </div>
              )}
            </article>
          </>,
          document.body,
        )}
    </section>
  );
}
