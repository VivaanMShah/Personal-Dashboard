"use client";
// Second brain (Ctrl+K): search everything the dashboard has seen (headlines, email, alerts, briefs, notes, chats, decisions,
// focus sessions), or ask a question and the local model answers from the matches with numbered sources.
// Data: /api/history/search, /api/brain/ask, /api/history/item/{id} (agent/history.py, agent/brain.py). Keyword search, no downloads.
import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import Markdown from "./Markdown";

const KINDS = ["all", "headline", "email", "alert", "brief", "note", "chat", "decision", "task", "focus"];
const day = (ts) => new Date(ts).toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" });

export default function Brain({ open, onClose }) {
  const [q, setQ] = useState("");
  const [kind, setKind] = useState("all");
  const [res, setRes] = useState(null);
  const [ans, setAns] = useState(null);
  const [item, setItem] = useState(null);
  const [busy, setBusy] = useState(false);
  const [stats, setStats] = useState(null);
  const inp = useRef(null);

  useEffect(() => {
    if (!open) return;
    setTimeout(() => inp.current?.focus(), 30);
    api("/api/history/stats")
      .then(setStats)
      .catch(() => {});
    const k = (e) => e.key === "Escape" && onClose();
    addEventListener("keydown", k);
    return () => removeEventListener("keydown", k);
  }, [open]);
  useEffect(() => {
    if (!open || q.trim().length < 2) return setRes(null);
    const t = setTimeout(() => {
      api(`/api/history/search?q=${encodeURIComponent(q)}&limit=25${kind !== "all" ? `&kinds=${kind}` : ""}`)
        .then(setRes)
        .catch(() => {});
    }, 200);
    return () => clearTimeout(t);
  }, [q, kind, open]);

  const ask = async (e) => {
    e?.preventDefault();
    if (q.trim().length < 3) return;
    setBusy(true);
    setAns(null);
    setItem(null);
    try {
      setAns(await api("/api/brain/ask", "POST", { q }));
    } catch (x) {
      setAns({ answer: x.message, sources: [] });
    }
    setBusy(false);
  };
  const view = async (r) => {
    if (r.url && !["chat", "note", "brief", "decision", "focus"].includes(r.kind))
      return window.open(r.url, "_blank", "noopener");
    setItem(await api(`/api/history/item/${r.id}`).catch(() => null));
  };
  if (!open) return null;
  const total = stats ? Object.values(stats.items || {}).reduce((a, b) => a + b, 0) : 0;

  return (
    <div className="br-bg" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="br" role="dialog" aria-label="Search your history">
        <form className="br-q" onSubmit={ask}>
          <span className="br-i">⌕</span>
          <input
            ref={inp}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search everything, or ask (Enter) — e.g. what did I decide about RKLB?"
          />
          <button className="btn sm acc" disabled={busy || q.trim().length < 3}>
            {busy ? "…" : "Ask"}
          </button>
        </form>
        <div className="br-k">
          {KINDS.map((k) => (
            <button key={k} className={`chip ${kind === k ? "on" : ""}`} onClick={() => setKind(k)}>
              {k}
            </button>
          ))}
        </div>
        <div className="br-body">
          {ans && (
            <div className="br-ans">
              <Markdown text={ans.answer || ans.note || "No answer."} />
              {!!ans.sources?.length && (
                <div className="br-src">
                  {ans.sources.map((s, i) => (
                    <button key={s.id} className="chip s" onClick={() => view(s)}>
                      [{i + 1}] {s.kind} · {day(s.ts)} · {s.title?.slice(0, 50)}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
          {item && (
            <div className="br-item">
              <div className="dim s">
                {item.kind} · {day(item.ts)}{" "}
                <button className="link" onClick={() => setItem(null)}>
                  close
                </button>
              </div>
              <b>{item.title}</b>
              <div className="br-text">
                <Markdown text={item.body || ""} />
              </div>
            </div>
          )}
          {!item &&
            res?.results?.map((r) => (
              <button key={r.id} className="br-r" onClick={() => view(r)}>
                <span className="br-kind">{r.kind}</span>
                <span className="br-t">
                  {r.title}
                  <span className="dim s br-sn">{r.snip}</span>
                </span>
                <span className="dim s">{day(r.ts)}</span>
              </button>
            ))}
          {!item && res && !res.results.length && (
            <div className="empty">No matches. Try fewer words, or press Enter to ask.</div>
          )}
          {!res && !ans && (
            <div className="empty dim s">
              {total
                ? `${total.toLocaleString()} things remembered since ${day(stats.since)}.`
                : "Nothing remembered yet."}{" "}
              Ctrl+K anywhere opens this.
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
