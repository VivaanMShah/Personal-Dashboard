"use client";
// Research desk on the Markets tab: news about your stocks, coming events, unusual moves, SEC filings,
// the portfolio check and paper trade ideas (research lives in Studio.jsx). Data: /api/invest/* (agent/routes/invest.py).
import { useEffect, useState } from "react";
import { api } from "../shared/api";
import { ago } from "../shared/api";
import TradeIdeas from "./TradeIdeas";
import { Peek } from "../shared/ui";

const day = (d) => new Date(d + "T12:00").toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
const until = (d) => {
  const n = Math.round((new Date(d + "T12:00") - new Date(new Date().toDateString() + " 12:00")) / 864e5);
  return n === 0 ? "today" : n === 1 ? "tomorrow" : `in ${n}d`;
};

function Rerun({ what, onDone, title }) {
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try {
      await api(`/api/invest/refresh/${what}`, "POST");
    } catch {}
    setTimeout(() => {
      onDone();
      setBusy(false);
    }, 6000);
  };
  return (
    <button className="btn sm" disabled={busy} onClick={go} title={title || "Check again now"}>
      {busy ? "…" : "↻"}
    </button>
  );
}

function News({ d }) {
  const items = d?.items || [];
  return (
    <section className="card dk">
      <h2>
        <span className="ic">⚡</span>Your stocks in the news
      </h2>
      {!items.length && <div className="empty">No recent breaking stories about your holdings or watchlist.</div>}
      <div className="dk-list">
        {items.slice(0, 12).map((i) => (
          <a
            className="dk-row"
            key={i.id}
            href={i.link || i.permalink}
            target="_blank"
            rel="noreferrer"
            title={i.why || ""}
          >
            <span className="dk-tk">
              {i.tickers.map((t) => (
                <b key={t} className={i.held.includes(t) ? "held" : ""}>
                  {t}
                </b>
              ))}
            </span>
            <span className="dk-t">
              {i.title}
              {i.why && <span className="dk-w">{i.why}</span>}
            </span>
            <span className="dk-at">{i.found ? ago(i.found) : ""}</span>
          </a>
        ))}
      </div>
    </section>
  );
}

function Events({ d, reload }) {
  const items = d?.items || [];
  return (
    <section className="card dk">
      <h2>
        <span className="ic">◷</span>Coming up
        <span className="r">
          <Rerun what="events" onDone={reload} />
        </span>
      </h2>
      {!items.length && <div className="empty">{d?.checked ? "Nothing in the next 45 days." : "Not checked yet."}</div>}
      <div className="dk-list">
        {items.slice(0, 14).map((e, i) => (
          <div className="dk-row" key={i} title={e.detail || ""}>
            <span className="dk-d">{day(e.date.slice(0, 10))}</span>
            <span className="dk-t">
              {e.held ? <b>{e.title}</b> : e.title}
              {e.detail && <span className="dk-w">{e.detail}</span>}
            </span>
            <span className={`dk-at ${e.kind === "macro" || e.kind === "fomc" ? "warn" : ""}`}>
              {until(e.date.slice(0, 10))}
            </span>
          </div>
        ))}
      </div>
      {!!d?.errors?.length && (
        <div className="dim s" title={d.errors.join("\n")}>
          {d.errors.length} lookups failed
        </div>
      )}
    </section>
  );
}

function Screens({ d, reload }) {
  const items = [...(d?.items || [])].sort((a, b) => b.held - a.held || b.strong - a.strong);
  return (
    <section className="card dk">
      <h2>
        <span className="ic">◎</span>Unusual moves
        <span className="r">
          {d?.asof && <span className="dim">{d.asof}</span>}
          <Rerun what="screens" onDone={reload} />
        </span>
      </h2>
      {!items.length && <div className="empty">{d?.checked ? "Nothing unusual today." : "Not checked yet."}</div>}
      <div className="dk-list">
        {items.slice(0, 14).map((x, i) => (
          <div className="dk-row" key={i}>
            <span className="dk-tk">
              <b className={x.held ? "held" : ""}>{x.symbol}</b>
            </span>
            <span className={`dk-t ${x.strong ? "strong" : ""}`}>{x.text}</span>
            <span className="dk-at">{x.kind}</span>
          </div>
        ))}
      </div>
    </section>
  );
}

function Filings({ d, reload }) {
  const items = d?.items || [];
  const blocked = (d?.errors || []).some((e) => /403|user.agent/i.test(e));
  return (
    <section className="card dk">
      <h2>
        <span className="ic">§</span>SEC filings
        <span className="r">
          <Rerun what="filings" onDone={reload} />
        </span>
      </h2>
      {blocked && (
        <div className="dk-hint">
          SEC asks for a contact. Set <code>[invest] sec_user_agent = "Your Name you@mail.com"</code> in config.toml.
        </div>
      )}
      {!items.length && !blocked && (
        <div className="empty">{d?.checked ? "No filings in the last 30 days." : "Not checked yet."}</div>
      )}
      <div className="dk-list">
        {items.slice(0, 14).map((f) => (
          <a className="dk-row" key={f.accession} href={f.url} target="_blank" rel="noreferrer">
            <span className="dk-tk">
              <b className={f.held ? "held" : ""}>{f.symbol}</b>
            </span>
            <span className="dk-t">
              <span className="chip">{f.form}</span> {f.summary}
            </span>
            <span className="dk-at">{f.date}</span>
          </a>
        ))}
      </div>
    </section>
  );
}

function Risk({ d, reload }) {
  if (!d?.checked)
    return (
      <section className="card dk">
        <h2>
          <span className="ic">▲</span>Portfolio check
          <span className="r">
            <Rerun what="risk" onDone={reload} />
          </span>
        </h2>
        <div className="empty">Not checked yet.</div>
      </section>
    );
  const dd = d.drawdown;
  return (
    <section className="card dk">
      <h2>
        <span className="ic">▲</span>Portfolio check
        <span className="r">
          <span className="dim">{d.asof || d.checked.slice(0, 10)}</span>
          <Rerun what="risk" onDone={reload} />
        </span>
      </h2>
      <div className="dk-list">
        {!d.findings.length && <div className="empty">No warnings.</div>}
        {d.findings.map((f) => (
          <div key={f.key} className={`dk-f ${f.level}`}>
            {f.level === "warn" ? "⚠ " : "· "}
            {f.text}
          </div>
        ))}
      </div>
      <div className="dk-bars">
        {d.sectors.slice(0, 6).map((s) => (
          <div key={s.name} className="dk-bar" title={`${s.name} ${s.pct}%`}>
            <span>{s.name}</span>
            <i style={{ width: `${Math.min(100, s.pct)}%` }} />
            <em>{s.pct.toFixed(0)}%</em>
          </div>
        ))}
      </div>
      <div className="dim s">
        {dd && (
          <>
            {dd.current}% from the 6-month peak ({dd.peak_date}) · worst {dd.max}%
          </>
        )}
        {d.corr && <> · avg correlation {d.corr.avg}</>}
        {d.synced_at && <> · holdings synced {String(d.synced_at).slice(0, 10)}</>}
      </div>
    </section>
  );
}

export default function Desk() {
  const [D, setD] = useState({});
  const load = async () => {
    const parts = ["news", "events", "screens", "filings", "risk", "status"];
    const got = await Promise.all(parts.map((p) => api(`/api/invest/${p}`).catch(() => null)));
    setD(Object.fromEntries(parts.map((p, i) => [p, got[i]])));
  };
  useEffect(() => {
    load();
    const t = setInterval(load, 120000);
    return () => clearInterval(t);
  }, []);
  return (
    <div className="rdesk">
      <div className="rdesk-hd">
        <h3>Feeds</h3>
        <span className="dim s">news, events, unusual moves, filings and paper ideas for your stocks</span>
      </div>
      <div className="rdesk-grid">
        <Peek>
          <News d={D.news} />
        </Peek>
        <Peek>
          <Events d={D.events} reload={load} />
        </Peek>
        <Peek>
          <Screens d={D.screens} reload={load} />
        </Peek>
        <Peek>
          <Risk d={D.risk} reload={load} />
        </Peek>
        <Peek>
          <Filings d={D.filings} reload={load} />
        </Peek>
        <Peek max={520}>
          <TradeIdeas />
        </Peek>
      </div>
    </div>
  );
}
