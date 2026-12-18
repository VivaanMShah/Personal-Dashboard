"use client";
// The daily brief (written by your local model), laid out as a briefing: headline, top priorities (linked to the real tasks),
// email, market (with live index chips) and world. Parses the plain-text brief; anything that
// doesn't match still shows as a plain line, so an odd brief never disappears.
import { useEffect, useState } from "react";
import { due as dueDate } from "../shared/api";

const HEAD = /^\**([A-Z][A-Z ]{2,})\**(?:\s*\(([^)]*)\))?\s*:\**\s*(.*)$/;
const TODAY_ITEM = /^(.+?)\s*\(([^)]+)\)\s*[—–-]+\s*due\s+(.+)$/i;

export function parseBrief(text) {
  const sections = {};
  const order = [];
  let cur = null;
  for (const raw of (text || "").split("\n")) {
    const line = raw.trim().replace(/\*\*/g, "");
    if (!line) continue;
    const m = HEAD.exec(line);
    if (m) {
      const key = m[1]
        .trim()
        .toLowerCase()
        .replace(/^markets$/, "market");
      cur = sections[key] = { key, note: m[2] || "", items: [] };
      order.push(key);
      if (m[3]) cur.items.push(m[3]);
      continue;
    }
    if (!cur) {
      cur = sections.notes = { key: "notes", note: "", items: [] };
      order.push("notes");
    }
    cur.items.push(line.replace(/^[-•*]\s+/, ""));
  }
  return { sections, order };
}

// colour +1.2% / -0.8%
function pct(text) {
  return String(text)
    .split(/([+\-−]\d+(?:\.\d+)?%)/)
    .map((p, i) =>
      i % 2 ? (
        <span key={i} className={`bf-pct ${p.startsWith("+") ? "up" : "down"}`}>
          {p}
        </span>
      ) : (
        p
      ),
    );
}

function countdown(d, now) {
  if (!d) return "";
  const ms = d - now;
  if (ms < 0) return "overdue";
  const h = ms / 36e5;
  if (h < 1) return `in ${Math.max(1, Math.round(ms / 6e4))}m`;
  if (h < 24) return `in ${Math.round(h)}h`;
  return `in ${Math.round(h / 24)}d`;
}

// "Nothing urgent", "No email data…", "None", "No new mail": not something to act on
const nothing = (t) => /^(nothing|none\b|no (urgent|new|email|emails|mail|unread|replies))/i.test(String(t).trim());
const KIND_ICON = {
  exam: "✎",
  quiz: "?",
  lab: "⚗",
  project: "◆",
  homework: "✓",
  reading: "❧",
  discussion: "✉",
  assignment: "•",
};

// match a brief line to a live task; a line whose task is gone was finished since the brief was written
function live(items, tasks) {
  return items
    .map((raw) => {
      const m = TODAY_ITEM.exec(raw);
      const title = m ? m[1].trim() : raw;
      const t = m && tasks.find((x) => x.title === title || title.includes(x.title) || x.title.includes(title));
      return { raw, m, title, t, gone: !!m && !t };
    })
    .filter((x) => !x.gone);
}

/** Titles the brief lists that are no longer on your list (finished since it was written). */
export function finishedTitles(text, tasks) {
  const today = parseBrief(text).sections.today?.items || [];
  const kept = new Set(live(today, tasks).map((x) => x.raw));
  return today
    .filter((r) => !kept.has(r))
    .map((r) => TODAY_ITEM.exec(r)?.[1].trim())
    .filter(Boolean);
}

function Priorities({ items, tasks, now }) {
  const rows = live(items, tasks);
  if (!rows.length) return <div className="bf-clear">✓ Everything from this brief is done.</div>;
  return (
    <ol className="bf-pri">
      {rows.map(({ m, title, t }, i) => {
        const d = t && dueDate(t.due);
        const cd = d ? countdown(d, now) : "";
        const urgent = d && d - now < 864e5;
        const body = (
          <>
            <span className="bf-n">{t?.kind ? KIND_ICON[t.kind] || i + 1 : i + 1}</span>
            <span className="bf-pt">
              <b>{title}</b>
              {m && (
                <span className="bf-meta">
                  <span className="chip">{m[2]}</span>
                </span>
              )}
            </span>
            {cd && <span className={`bf-cd ${urgent ? "hot" : ""}`}>{cd}</span>}
          </>
        );
        return (
          <li key={title} className={urgent ? "urgent" : ""}>
            {t?.url ? (
              <a
                href={t.url}
                target="_blank"
                rel="noreferrer"
                title={t.source === "notion" ? "Open in Notion" : "Open it"}
              >
                {body}
              </a>
            ) : (
              <div>{body}</div>
            )}
          </li>
        );
      })}
    </ol>
  );
}

function Section({ icon, title, note, cls, children }) {
  return (
    <div className={`bf-sec ${cls}`}>
      <div className="bf-h">
        <span className="bf-ic">{icon}</span>
        {title}
        {note && <span className="chip">{note}</span>}
      </div>
      {children}
    </div>
  );
}

const Bullets = ({ items }) => (
  <ul className="bf-list">
    {items.map((t, i) => (
      <li key={i} className={nothing(t) ? "nil" : ""}>
        {pct(t)}
      </li>
    ))}
  </ul>
);

function ago(at, now) {
  const m = Math.round((now - new Date(at)) / 6e4);
  if (m < 1) return "just now";
  if (m < 60) return `${m} min ago`;
  if (m < 24 * 60) return `${Math.round(m / 60)}h ago`;
  return `${Math.round(m / 1440)}d ago`;
}

export default function Brief({ brief, S, onRegenerate, regenerating, priorities = true, children }) {
  const [now, setNow] = useState(() => new Date());
  const [collapsed, setCollapsed] = useState(false);
  useEffect(() => {
    try {
      setCollapsed(localStorage.getItem("brief-collapsed") === "1");
    } catch {}
    const t = setInterval(() => setNow(new Date()), 60000);
    return () => clearInterval(t);
  }, []);
  const toggle = () =>
    setCollapsed((c) => {
      try {
        localStorage.setItem("brief-collapsed", c ? "0" : "1");
      } catch {}
      return !c;
    });

  const { sections, order } = parseBrief(brief.text);
  const at = new Date(brief.at);
  const h = at.getHours();
  const title = h < 12 ? "Morning brief" : h < 18 ? "Afternoon brief" : "Evening brief";
  const tasks = (S.tasks || []).filter((t) => t.title);
  const mail = (sections.email?.items || []).filter((t) => !nothing(t));
  const known = new Set(["today", "email", "market", "world"]); // market: shown on the Markets tab, not here

  return (
    <section className={`card brief-card ${collapsed ? "collapsed" : ""}`}>
      <div className="bf-hero">
        <div className="bf-hero-t">
          <h2 className="bf-title" title={`Written by ${brief.by || "your local model"} ${ago(at, now)}`}>
            {title}
          </h2>
        </div>
        <div className="bf-actions">
          <button className="cz-b" onClick={onRegenerate} disabled={regenerating} title="New brief">
            {regenerating ? <span className="spin" /> : "↻"}
          </button>
          <button
            className="cz-b"
            onClick={toggle}
            title={collapsed ? "Expand" : "Collapse"}
            aria-expanded={!collapsed}
          >
            {collapsed ? "▾" : "▴"}
          </button>
        </div>
      </div>

      {!collapsed && (
        <div className="bf-body">
          {priorities && sections.today && (
            <Section icon="✓" title="Priorities" cls="bf-today">
              <Priorities items={sections.today.items} tasks={tasks} now={now} />
            </Section>
          )}
          {!!mail.length && (
            <Section icon="✉" title="Email" cls="bf-email">
              <Bullets items={mail} />
            </Section>
          )}
          {/* market summary lives on the Markets tab now */}
          {sections.world && (
            <Section icon="◉" title="World" cls="bf-world">
              <Bullets items={sections.world.items} />
            </Section>
          )}
          {order
            .filter((k) => !known.has(k))
            .map((k) => (
              <Section key={k} icon="•" title={k[0].toUpperCase() + k.slice(1)} cls="bf-notes">
                <Bullets items={sections[k].items} />
              </Section>
            ))}
          {children}
        </div>
      )}
    </section>
  );
}
