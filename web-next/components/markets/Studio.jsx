"use client";
// Research studio: type a ticker (or a topic) and the room fills in around you.
//   left    the research note, written live by the local model (and Hermes' deep research when you ask for it)
//   centre  the chart with what happened on it: N news, F filings, E events, J your thesis, plus the options-implied range
//   right   the documents: news with images, filings, coming events, your thesis, earlier notes, history matches
// Data: /api/research/context, /api/research/brief (SSE), /api/heatmap/history, /api/jobs (agent/research.py). Not advice.
import { useEffect, useMemo, useRef, useState } from "react";
import { api, stream } from "../shared/api";
import { startJob, waitNote } from "../shared/api";
import Markdown from "../shared/Markdown";
import PriceChart, { RANGES } from "../heatmap/PriceChart";

const SUGGEST = ["NVDA", "RKLB", "SOFI", "fed rate hike", "AI capex"];
const KIND = { N: "News", F: "Filing", E: "Event", J: "Your thesis", I: "Paper idea" };
const day = (s) =>
  s
    ? new Date(String(s).length === 10 ? s + "T12:00" : s).toLocaleDateString([], { month: "short", day: "numeric" })
    : "";
const big = (n) =>
  n == null
    ? "—"
    : n >= 1e12
      ? `$${(n / 1e12).toFixed(2)}T`
      : n >= 1e9
        ? `$${(n / 1e9).toFixed(1)}B`
        : `$${(n / 1e6).toFixed(0)}M`;
const pct = (x) => (x == null ? "—" : `${x > 0 ? "+" : ""}${(+x).toFixed(2)}%`);

function Doc({ i, children, className = "", href }) {
  const Tag = href ? "a" : "div";
  return (
    <Tag
      className={`st-doc ${className}`}
      style={{ animationDelay: `${Math.min(i, 14) * 70}ms` }}
      {...(href ? { href, target: "_blank", rel: "noreferrer" } : {})}
    >
      {children}
    </Tag>
  );
}

export default function Studio({ universe = [] }) {
  const [q, setQ] = useState("");
  const [ctx, setCtx] = useState(null);
  const [chart, setChart] = useState(null);
  const [range, setRange] = useState("6M");
  const [note, setNote] = useState({ text: "", state: "idle", by: "" });
  const [deep, setDeep] = useState(null); // {state, text, id}
  const [loading, setLoading] = useState(false);
  const [hover, setHover] = useState(null);
  const ctl = useRef(null);
  const asked = useRef("");

  // typing -> (debounced) gather everything, then write the note
  useEffect(() => {
    const term = q.trim();
    if (term.length < 2 || term === asked.current) return;
    const t = setTimeout(() => run(term), 650);
    return () => clearTimeout(t);
  }, [q]);

  const run = async (term) => {
    asked.current = term;
    ctl.current?.abort();
    const ac = new AbortController();
    ctl.current = ac;
    setLoading(true);
    setDeep(null);
    setNote({ text: "", state: "gathering", by: "" });
    let c;
    try {
      c = await api(`/api/research/context?q=${encodeURIComponent(term)}`);
    } catch (e) {
      setLoading(false);
      return setNote({ text: e.message, state: "error", by: "" });
    }
    if (ac.signal.aborted) return;
    setCtx(c);
    setLoading(false);
    setChart(null);
    if (c.type === "ticker")
      api(`/api/heatmap/history/${c.symbol}?ind=sma50,sma200`)
        .then((d) => !ac.signal.aborted && setChart(d))
        .catch(() => {});
    setNote({ text: "", state: "writing", by: "" });
    try {
      await stream(
        "/api/research/brief",
        { q: term },
        (ev) => {
          if (ev.type === "text") setNote((n) => ({ ...n, text: n.text + ev.data }));
          else if (ev.type === "done") setNote((n) => ({ ...n, state: "done", by: ev.data }));
          else if (ev.type === "error") setNote({ text: ev.data, state: "error", by: "" });
        },
        ac.signal,
      );
    } catch (e) {
      if (!ac.signal.aborted) setNote((n) => ({ ...n, state: n.text ? "done" : "error", text: n.text || e.message }));
    }
  };
  useEffect(() => () => ctl.current?.abort(), []);

  const deepResearch = async () => {
    if (!ctx?.symbol) return;
    setDeep({ state: "running", text: "" });
    try {
      const n = await startJob("research", { symbol: ctx.symbol });
      setDeep({ state: "running", text: "", id: n.id });
      const done = await waitNote(n.id, (x) => setDeep((d) => ({ ...d, state: x.status })));
      setDeep({
        state: done?.status || "error",
        text: done?.text || done?.error || "Still running; it will land in Agent notes.",
        id: n.id,
      });
    } catch (e) {
      setDeep({ state: "error", text: e.message });
    }
  };

  const p = ctx?.profile;
  const lines = useMemo(
    () =>
      ctx?.move
        ? [
            { price: ctx.move.range[1], title: `+1σ ${ctx.move.expiry.slice(5)}` },
            { price: ctx.move.range[0], title: `−1σ ${ctx.move.expiry.slice(5)}` },
            ...(p?.target ? [{ price: p.target, title: "analyst target" }] : []),
          ]
        : [],
    [ctx],
  );
  const markersOn = ctx?.markers || [];
  const hovered = hover && markersOn.filter((m) => m.time === hover.time);
  const lo = p?.lo52,
    hi = p?.hi52,
    pos = lo && hi && hi > lo ? ((p.price - lo) / (hi - lo)) * 100 : null;

  let i = 0; // stagger docs as they arrive
  const docs = [];
  if (ctx?.type === "ticker") {
    const [lead, ...rest] = ctx.news;
    if (lead)
      docs.push(
        <Doc key="lead" i={i++} className="lead" href={lead.url}>
          {lead.image && <img src={lead.image} alt="" loading="lazy" referrerPolicy="no-referrer" />}
          <div className="st-dk">
            {lead.source} · {day(lead.at)}
            {lead.kind === "video" ? " · video" : ""}
          </div>
          <b>{lead.title}</b>
          {lead.summary && <div className="st-ds">{lead.summary}</div>}
        </Doc>,
      );
    if (ctx.journal)
      docs.push(
        <Doc key="j" i={i++} className="thesis">
          <div className="st-dk">
            Your thesis · conviction {ctx.journal.conviction}/5 · {day(ctx.journal.created)}
          </div>
          <div>{ctx.journal.thesis}</div>
          {ctx.journal.sell_if && <div className="st-ds">Sell if: {ctx.journal.sell_if}</div>}
        </Doc>,
      );
    ctx.events.forEach((e, k) =>
      docs.push(
        <Doc key={`e${k}`} i={i++} className="ev">
          <div className="st-dk">Coming up · {day(e.date?.slice(0, 10))}</div>
          <b>{e.title}</b>
        </Doc>,
      ),
    );
    ctx.filings.forEach((f) =>
      docs.push(
        <Doc key={f.accession} i={i++} href={f.url}>
          <div className="st-dk">
            SEC {f.form} · {day(f.date)}
          </div>
          <b>{f.summary}</b>
        </Doc>,
      ),
    );
    rest.forEach((n, k) =>
      docs.push(
        <Doc key={`n${k}`} i={i++} className="news" href={n.url}>
          {n.image && <img src={n.image} alt="" loading="lazy" referrerPolicy="no-referrer" />}
          <div>
            <div className="st-dk">
              {n.source} · {day(n.at)}
            </div>
            <b>{n.title}</b>
          </div>
        </Doc>,
      ),
    );
    ctx.breaking.forEach((n, k) =>
      docs.push(
        <Doc key={`b${k}`} i={i++} href={n.url}>
          <div className="st-dk">Breaking · {day(n.at)}</div>
          <b>{n.title}</b>
          {n.why && <div className="st-ds">{n.why}</div>}
        </Doc>,
      ),
    );
  }
  (ctx?.history || []).forEach((h) =>
    docs.push(
      <Doc key={`h${h.id}`} i={i++} href={h.url || undefined}>
        <div className="st-dk">
          From your history · {h.kind} · {day(h.at)}
        </div>
        <b>{h.title}</b>
        {h.snip && <div className="st-ds">{h.snip}</div>}
      </Doc>,
    ),
  );

  return (
    <section className={`studio ${ctx ? "on" : ""}`}>
      <div className="st-bar">
        <div className="st-q">
          <span className="st-prompt">Research</span>
          <input
            value={q}
            onChange={(e) => setQ(e.target.value.trimStart())}
            list="st-uni"
            spellCheck={false}
            onKeyDown={(e) => e.key === "Enter" && q.trim() && run(q.trim())}
            placeholder="a ticker like RKLB, or a topic like fed rate hike"
            aria-label="Research a ticker or topic"
          />
          <datalist id="st-uni">
            {universe.map((s) => (
              <option key={s} value={s} />
            ))}
          </datalist>
          {loading && <span className="st-spin" aria-label="Gathering" />}
        </div>
        {!ctx && (
          <div className="st-sug">
            {SUGGEST.map((s) => (
              <button key={s} className="chip" onClick={() => setQ(s)}>
                {s}
              </button>
            ))}
          </div>
        )}
      </div>

      {ctx?.type === "ticker" && p && (
        <div className="st-head">
          <div className="st-id">
            <div className="st-sym">{ctx.symbol}</div>
            <div className="st-name">
              {p.name}
              <span>{[p.sector, p.industry].filter(Boolean).join(" · ")}</span>
            </div>
          </div>
          <div className="st-px">
            <b>${p.price}</b>
            <span className={p.change_pct >= 0 ? "up" : "down"}>{pct(p.change_pct)}</span>
          </div>
          <dl className="st-facts">
            <div>
              <dt>Mkt cap</dt>
              <dd>{big(p.market_cap)}</dd>
            </div>
            <div>
              <dt>P/E · fwd</dt>
              <dd>
                {p.pe ? p.pe.toFixed(1) : "—"} · {p.fwd_pe ? p.fwd_pe.toFixed(1) : "—"}
              </dd>
            </div>
            <div>
              <dt>Target</dt>
              <dd>{p.target ? `$${p.target.toFixed(0)}` : "—"}</dd>
            </div>
            {ctx.move && (
              <div>
                <dt>Implied move</dt>
                <dd>
                  ±{ctx.move.expected_move_pct}% <small>by {day(ctx.move.expiry)}</small>
                </dd>
              </div>
            )}
            {pos != null && (
              <div className="st-52">
                <dt>52-week</dt>
                <dd>
                  <small>{lo.toFixed(0)}</small>
                  <i>
                    <em style={{ left: `${Math.min(100, Math.max(0, pos))}%` }} />
                  </i>
                  <small>{hi.toFixed(0)}</small>
                </dd>
              </div>
            )}
          </dl>
        </div>
      )}

      {ctx && (
        <div className={`st-room ${ctx.type}`}>
          <article className="st-note">
            <div className="st-nh">
              <span className={`st-live ${note.state}`}>
                {note.state === "writing"
                  ? "Writing"
                  : note.state === "gathering"
                    ? "Gathering"
                    : note.state === "error"
                      ? "Note"
                      : "Research note"}
              </span>
              {ctx.type === "ticker" && (
                <button
                  className="btn sm"
                  onClick={deepResearch}
                  disabled={deep?.state === "running" || deep?.state === "queued"}
                  title="Hermes searches the web and writes a longer note with sources (a few minutes)"
                >
                  {deep?.state === "running" || deep?.state === "queued" ? "Hermes is researching…" : "Deep research"}
                </button>
              )}
            </div>
            <div className={`st-text ${note.state === "writing" ? "caret" : ""}`}>
              {note.text ? <Markdown text={note.text} /> : note.state === "error" ? null : <div className="skel" />}
            </div>
            {note.state === "done" && (
              <div className="st-by">
                Written by {note.by} from the documents on the right,{" "}
                {new Date().toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" })}. Not advice.
              </div>
            )}
            {deep?.text && (
              <div className="st-deep">
                <div className="st-dk">Hermes · deep research</div>
                <Markdown text={deep.text} />
              </div>
            )}
          </article>

          {ctx.type === "ticker" && (
            <div className="st-chart">
              <div className="st-ch">
                <div className="seg">
                  {Object.keys(RANGES).map((r) => (
                    <button key={r} className={range === r ? "on" : ""} onClick={() => setRange(r)}>
                      {r}
                    </button>
                  ))}
                </div>
                <div className="st-legend">
                  {Object.entries(KIND)
                    .filter(([k]) => markersOn.some((m) => m.kind === k))
                    .map(([k, l]) => (
                      <span key={k} className={`mk-${k}`}>
                        <b>{k}</b>
                        {l}
                      </span>
                    ))}
                </div>
              </div>
              {chart ? (
                <PriceChart data={chart} range={range} markers={markersOn} lines={lines} onHover={setHover} compact />
              ) : (
                <div className="skel" style={{ height: 300 }} />
              )}
              <div className="st-hov">
                {hover ? (
                  <>
                    <span>
                      {day(hover.time)} · close ${hover.close?.toFixed(2)}
                    </span>
                    {hovered?.map((m, k) => (
                      <span key={k} className={`mk-${m.kind}`}>
                        <b>{m.kind}</b>
                        {m.text}
                      </span>
                    ))}
                  </>
                ) : (
                  <span className="dim">
                    Hover the chart: markers show what happened that day. Dashed lines: the options-implied range
                    {p?.target ? " and analyst target" : ""}.
                  </span>
                )}
              </div>
            </div>
          )}

          <aside className="st-docs">
            <div className="st-dh">
              Documents <span>{docs.length}</span>
            </div>
            {docs.length ? docs : <div className="empty">Nothing on file about this yet.</div>}
          </aside>
        </div>
      )}
    </section>
  );
}
