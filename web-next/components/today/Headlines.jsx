"use client";
import { rel } from "../shared/api";
// Two columns (Markets | World): a lead story with image + summary, then a compact list.
// Read stories fade; stories under an hour old get a "new" dot. On phones, a toggle picks the column.
import { useEffect, useState } from "react";
import { usePrefs } from "../shared/prefs";

const COLS = [
  ["news_market", "Markets", "↗"],
  ["news_world", "World", "◉"],
  ["breaking", "Breaking", "⚡"],
];
const READ_KEY = "news-read";

function ago(d, now) {
  const t = Date.parse(d);
  if (!t) return "";
  const m = Math.round((now - t) / 60000);
  if (m < 1) return "just now";
  if (m < 60) return `${m}m ago`;
  if (m < 48 * 60) return `${Math.round(m / 60)}h ago`;
  return `${Math.round(m / 1440)}d ago`;
}

// one steady colour per outlet
function srcColor(name) {
  let h = 0;
  for (const c of name || "") h = (h * 31 + c.charCodeAt(0)) % 360;
  return `hsl(${h} 55% 50%)`;
}

function Source({ n, now }) {
  return (
    <span className="hl-src">
      <i style={{ background: srcColor(n.source) }} />
      {n.source}
      {n.published && (
        <>
          <span className="dot">·</span>
          {ago(n.published, now)}
        </>
      )}
    </span>
  );
}

function Img({ src }) {
  const [ok, setOk] = useState(true);
  if (!src || !ok) return null;
  return <img src={src} alt="" loading="lazy" referrerPolicy="no-referrer" onError={() => setOk(false)} />;
}

function Column({ items, title, icon, max, read, markRead, now }) {
  const [more, setMore] = useState(false);
  const fresh = (n) => now - Date.parse(n.published) < 36e5;
  // newest first across all outlets; lead with a recent story that has a picture, if there is one
  const sorted = [...items].sort((a, b) => (Date.parse(b.published) || 0) - (Date.parse(a.published) || 0));
  const li = sorted.slice(0, 4).findIndex((n) => n.image);
  const lead = sorted[li > 0 ? li : 0];
  const rest = sorted.filter((n) => n !== lead);
  const shown = rest.slice(0, more ? max - 1 : 4);

  return (
    <div className="hl-col">
      {!lead && <div className="empty">No headlines yet.</div>}
      {lead && (
        <a
          className={`hl-lead ${read.has(lead.url) ? "read" : ""} ${lead.image ? "" : "noimg"}`}
          href={lead.url}
          target="_blank"
          rel="noreferrer"
          onClick={() => markRead(lead.url)}
        >
          {lead.image && (
            <div className="hl-img">
              <Img src={lead.image} />
            </div>
          )}
          <div className="hl-lead-t">
            <b>
              {fresh(lead) && !read.has(lead.url) && <span className="hl-dot" />}
              {lead.title}
            </b>
            <Source n={lead} now={now} />
          </div>
        </a>
      )}
      <div className="hl-list">
        {shown.map((n) => (
          <a
            key={n.url || n.title}
            className={`hl-item ${read.has(n.url) ? "read" : ""}`}
            href={n.url}
            target="_blank"
            rel="noreferrer"
            onClick={() => markRead(n.url)}
            title={n.summary || n.title}
          >
            <div className="hl-item-t">
              <span className="hl-title">
                {fresh(n) && !read.has(n.url) && <span className="hl-dot" />}
                {n.title}
              </span>
              <Source n={n} now={now} />
            </div>
            {n.image && (
              <div className="hl-thumb">
                <Img src={n.image} />
              </div>
            )}
          </a>
        ))}
      </div>
      {rest.length > 4 && (
        <button className="hl-more" onClick={() => setMore((m) => !m)}>
          {more ? "Less" : "More"}
        </button>
      )}
    </div>
  );
}

// "model 7 · confirmed +1 · you hold it +1"
const breakdown = (parts) =>
  Object.entries(parts || {})
    .map(([k, v]) => (k === "model" ? `model ${v}` : `${k} ${v > 0 ? "+" : ""}${v}`))
    .join(" · ");

// Breaking: news stories your local model rated (same story from many outlets = one row), checked against Google News.
// Polled by the server every 2 min. Score = model + rules; hover the number for the breakdown.
function Breaking({ now }) {
  const [d, setD] = useState(null);
  const [more, setMore] = useState(false);
  useEffect(() => {
    const load = () =>
      fetch(rel("/api/breaking"))
        .then((r) => r.json())
        .then(setD)
        .catch(() => {});
    load();
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, []);
  if (!d) return <div className="empty">Loading…</div>;
  const items = d.items || [];
  const shown = items.slice(0, more ? 25 : 8);
  return (
    <div className="hl-col bk">
      <div className="bk-meta">
        {d.source === "reddit" ? "Reddit" : "News search (add Reddit keys in config.toml)"} · checked{" "}
        {d.checked ? ago(d.checked, now) : "—"}
      </div>
      {!items.length && <div className="empty">Nothing big yet. The model checks every 2 minutes.</div>}
      {shown.map((it) => {
        const src = it.confirmed?.[0];
        return (
          <a
            key={it.id}
            className={`bk-it s${Math.min(10, it.score)}`}
            href={src?.url || it.link || it.permalink}
            target="_blank"
            rel="noreferrer"
            title={`${it.why}${it.confirmed?.length ? "" : " (not confirmed by news outlets)"}`}
          >
            <span className="bk-score" title={it.parts ? `${it.score} = ${breakdown(it.parts)}` : ""}>
              {it.score}
            </span>
            <span className="bk-body">
              <span className="bk-title">
                {it.alerted && "🔔 "}
                {it.title}
              </span>
              <span className="hl-src">
                {it.cat && it.cat !== "other" && (
                  <>
                    <span className="bk-cat">{it.cat}</span>
                    <span className="dot">·</span>
                  </>
                )}
                {it.source === "reddit" ? `r/${it.sub} · ${it.ups} ups` : it.sub}
                {it.outlets?.length > 1 && (
                  <span className="bk-n" title={it.outlets.join(", ")}>
                    {" "}
                    +{it.outlets.length - 1} more
                  </span>
                )}
                <span className="dot">·</span>
                {ago(it.found, now)}
                <span className="dot">·</span>
                {src ? <span className="bk-ok">✓ {src.source}</span> : <span className="bk-un">unconfirmed</span>}
              </span>
              {it.why && (
                <span className="bk-why">
                  {it.why}
                  {it.parts && <span className="bk-parts"> · {breakdown(it.parts)}</span>}
                </span>
              )}
            </span>
          </a>
        );
      })}
      {items.length > 8 && (
        <button className="hl-more" onClick={() => setMore(!more)}>
          {more ? "Less" : "More"}
        </button>
      )}
    </div>
  );
}

export default function Headlines({ S }) {
  const { prefs } = usePrefs();
  const [read, setRead] = useState(new Set());
  const [mobileCol, setMobileCol] = useState("news_market");
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    try {
      setRead(new Set(JSON.parse(localStorage.getItem(READ_KEY) || "[]")));
    } catch {}
    const t = setInterval(() => setNow(Date.now()), 60000);
    return () => clearInterval(t);
  }, []);
  const markRead = (url) =>
    setRead((r) => {
      const n = new Set(r).add(url);
      try {
        localStorage.setItem(READ_KEY, JSON.stringify([...n].slice(-300)));
      } catch {}
      return n;
    });

  return (
    <section className="card hl">
      <h2>
        <span className="ic">◎</span>News
        <span className="r">
          <div className="seg hl-switch">
            {COLS.map(([k, l]) => (
              <button key={k} className={mobileCol === k ? "on" : ""} onClick={() => setMobileCol(k)}>
                {l}
              </button>
            ))}
          </div>
        </span>
      </h2>
      <div className="hl-cols one">
        {COLS.map(([k, l, ic]) => (
          <div key={k} className={`hl-wrap ${mobileCol === k ? "on" : ""}`}>
            {k === "breaking" ? (
              mobileCol === k && <Breaking now={now} />
            ) : (
              <Column
                items={S[k] || []}
                title={l}
                icon={ic}
                max={prefs.newsCount || 10}
                read={read}
                markRead={markRead}
                now={now}
              />
            )}
          </div>
        ))}
      </div>
    </section>
  );
}
