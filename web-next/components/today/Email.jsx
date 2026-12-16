"use client";
// Email card: mail from real people (inbox / filtered), with always/never-show rules per sender. Data: snapshot.email.
import { useEffect, useState } from "react";
import { api } from "../shared/api";
import { startJob, waitNote } from "../shared/api";
import Markdown from "../shared/Markdown";

// "@news.bloomberg.com" -> "@bloomberg.com" (rules match subdomains too)
const domain = (a) => (a && a.includes("@") ? "@" + a.split("@")[1].split(".").slice(-2).join(".") : a);
const webmail = (a) => /gmail|outlook|yahoo|icloud|hotmail/.test(a || "");
const when = (d) => {
  const t = new Date(d);
  if (isNaN(t)) return "";
  const today = new Date().toDateString() === t.toDateString();
  return today
    ? t.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
    : t.toLocaleDateString([], { month: "short", day: "numeric" });
};
const key = (m) => m.from_email || m.from;

// newest first; one row per sender, so 15 "SA Breaking News" become one folder you can open
function bySender(mail) {
  const g = {};
  for (const m of mail)
    (g[key(m)] ||= { key: key(m), from: m.from, from_email: m.from_email, items: [] }).items.push(m);
  return Object.values(g)
    .map((x) => ({ ...x, items: x.items.sort((a, b) => new Date(b.date) - new Date(a.date)) }))
    .sort((a, b) => new Date(b.items[0].date) - new Date(a.items[0].date));
}

function Msg({ m, showFrom, onOpen }) {
  return (
    <a
      className={`em-m ${m.unread ? "unread" : ""}`}
      href={m.url}
      target="_blank"
      rel="noreferrer"
      title={m.why || m.hidden || ""}
      onClick={() => onOpen?.(m.id)}
    >
      <span className="em-mt">
        {m.unread && <i className="em-dot" />}
        {showFrom && <b>{m.from} · </b>}
        {m.title}
      </span>
      <span className="em-at">{when(m.date)}</span>
      {(m.summary || m.snippet) && <span className="em-ms">{m.summary || m.snippet}</span>}
    </a>
  );
}

// Hermes drafts a reply to the newest message from this sender; you copy it or open it in your mail app. Nothing is sent.
function Draft({ m, to }) {
  const [note, setNote] = useState(null);
  const [err, setErr] = useState("");
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    setNote(null);
    setErr("");
  }, [m?.id]);
  const go = async () => {
    setErr("");
    try {
      const n = await startJob("draft", {
        email: {
          from: `${m.from} <${to || ""}>`,
          title: m.title,
          date: m.date,
          summary: m.summary,
          snippet: m.snippet,
        },
      });
      setNote(n);
      await waitNote(n.id, setNote);
    } catch (x) {
      setErr(x.message);
    }
  };
  const text = note?.status === "done" ? note.text.trim() : "";
  const subject = /^re:/i.test(m.title || "") ? m.title : `Re: ${m.title || ""}`;
  return (
    <div className="em-dr">
      {!note && (
        <button className="btn sm" onClick={go} title="Hermes writes a reply draft. You review and send it yourself.">
          Draft reply
        </button>
      )}
      {note && !text && note.status !== "error" && <span className="dim s">Hermes is drafting…</span>}
      {(err || note?.status === "error") && <span className="down s">{err || note.error || "Draft failed"}</span>}
      {text && (
        <>
          <div className="em-dt">
            <Markdown text={text} />
          </div>
          <div className="em-da">
            <button className="btn sm" onClick={() => navigator.clipboard.writeText(text).then(() => setCopied(true))}>
              {copied ? "Copied ✓" : "Copy"}
            </button>
            {to && (
              <a
                className="btn sm"
                href={`mailto:${to}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(text)}`}
              >
                Open in mail
              </a>
            )}
            <button
              className="btn sm"
              onClick={() => {
                setNote(null);
                setCopied(false);
              }}
            >
              Discard
            </button>
          </div>
        </>
      )}
    </div>
  );
}

export default function Email({ S, reload }) {
  const [tab, setTab] = useState("unread"); // unread | read | hidden
  const [open, setOpen] = useState(null); // sender key when drilled into a folder
  const [busy, setBusy] = useState(false);
  const [opened, setOpened] = useState(() => new Set()); // opened here: counts as read until Gmail confirms (~2 min)
  const seen = (m) => ({ ...m, unread: m.unread !== false && !opened.has(m.id) }); // older snapshots had unread mail only
  const keep = (S.email || []).map(seen);
  const hid = (S.email_hidden || []).map(seen);
  const unread = keep.filter((m) => m.unread);
  const read = keep.filter((m) => !m.unread);
  const groups = bySender(tab === "unread" ? unread : tab === "read" ? read : hid);
  const markOpened = (id) => setOpened((o) => new Set(o).add(id));
  const inbox = tab !== "hidden";
  const NAME = { unread: "Unread", read: "Read", hidden: "Filtered" };
  const folder = open && groups.find((g) => g.key === open);

  const rule = async (who, kind) => {
    setBusy(true);
    try {
      await api("/api/email/rule", "POST", { who, kind });
      await reload();
      setOpen(null);
    } catch {}
    setBusy(false);
  };
  const go = (t) => {
    setTab(t);
    setOpen(null);
  };

  return (
    <section className="card em-card" onKeyDown={(e) => e.key === "Escape" && setOpen(null)}>
      <h2>
        <span className="ic">✉</span>Email
        <span className="r">
          <div className="seg">
            <button className={tab === "unread" ? "on" : ""} onClick={() => go("unread")}>
              Unread {unread.length}
            </button>
            <button className={tab === "read" ? "on" : ""} onClick={() => go("read")}>
              Read {read.length}
            </button>
            <button
              className={tab === "hidden" ? "on" : ""}
              onClick={() => go("hidden")}
              title="Newsletters, promos and automated mail"
            >
              Filtered {hid.length}
            </button>
          </div>
        </span>
      </h2>

      {folder ? (
        <>
          <div className="em-crumb">
            <button className="em-back" onClick={() => setOpen(null)} autoFocus>
              ‹ {NAME[tab]}
            </button>
            <b title={folder.from_email}>{folder.from}</b>
            <span className="sp" />
            {inbox ? (
              <button
                className="btn sm"
                disabled={busy}
                onClick={() => rule(folder.from_email, "never")}
                title={`Hide everything from ${folder.from_email}`}
              >
                Mute
              </button>
            ) : (
              <>
                <button
                  className="btn sm"
                  disabled={busy}
                  onClick={() => rule(folder.from_email, "always")}
                  title={`Always show ${folder.from_email}`}
                >
                  Show sender
                </button>
                {folder.from_email && !webmail(folder.from_email) && (
                  <button className="btn sm" disabled={busy} onClick={() => rule(domain(folder.from_email), "always")}>
                    All {domain(folder.from_email).slice(1)}
                  </button>
                )}
              </>
            )}
          </div>
          {inbox && <Draft m={folder.items[0]} to={folder.from_email} />}
          <div className="em-list">
            {folder.items.map((m) => (
              <Msg key={m.id} m={m} onOpen={markOpened} />
            ))}
          </div>
        </>
      ) : (
        <div className="em-list">
          {!groups.length && (
            <div className="empty">
              {tab === "unread"
                ? "All caught up."
                : tab === "read"
                  ? "Nothing read in the last 3 days."
                  : "Nothing filtered."}
            </div>
          )}
          {groups.map((g) =>
            g.items.length === 1 && inbox ? (
              <div key={g.key} className="em-one">
                <Msg m={g.items[0]} showFrom onOpen={markOpened} />
                <button
                  className="em-go"
                  onClick={() => setOpen(g.key)}
                  title="Sender options"
                  aria-label={`Open ${g.from}`}
                >
                  ›
                </button>
              </div>
            ) : (
              <button
                key={g.key}
                className={`em-f ${g.items.some((m) => m.unread) && inbox ? "unread" : ""}`}
                onClick={() => setOpen(g.key)}
                title={g.from_email}
              >
                <span className="em-mt">
                  {g.items.some((m) => m.unread) && inbox && <i className="em-dot" />}
                  <b>{g.from}</b> · {g.items[0].title}
                </span>
                <span className="em-n">{g.items.length}</span>
                <span className="em-at">{when(g.items[0].date)}</span>
                <span className="em-go">›</span>
              </button>
            ),
          )}
        </div>
      )}
    </section>
  );
}
