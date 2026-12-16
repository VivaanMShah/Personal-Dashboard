"use client";
// Decision journal: why you hold each position and what would make you sell. The dashboard checks news/earnings/filings
// alerts against it (intact / weakened / broken) and scores each thesis vs the S&P 500. Data: /api/journal (agent/journal.py).
import { useEffect, useState } from "react";
import { api } from "../shared/api";

const BLANK = { symbol: "", thesis: "", sell_if: "", horizon: "1y", conviction: 3, status: "active" };
const VERD = { intact: "up", weakened: "", broken: "down", unchecked: "dim" };
const pct = (x) => (x == null ? "—" : `${x > 0 ? "+" : ""}${x.toFixed(1)}%`);

export default function Journal() {
  const [d, setD] = useState(null);
  const [f, setF] = useState(null);
  const [err, setErr] = useState("");
  const [open, setOpen] = useState(null);
  const load = () =>
    api("/api/journal")
      .then(setD)
      .catch(() => {});
  useEffect(() => {
    load();
    const fromHash = () => {
      const m = location.hash.match(/journal=([A-Za-z.\-]+)/);
      if (m) {
        setF({ ...BLANK, symbol: m[1].toUpperCase() });
        setTimeout(() => document.querySelector(".jr")?.scrollIntoView({ behavior: "smooth" }), 300);
      }
    };
    fromHash();
    addEventListener("hashchange", fromHash);
    return () => removeEventListener("hashchange", fromHash);
  }, []);

  const save = async (e) => {
    e.preventDefault();
    setErr("");
    try {
      await api("/api/journal", "POST", { ...f, conviction: +f.conviction });
      setF(null);
      load();
    } catch (x) {
      setErr(x.message);
    }
  };
  const del = async (s) => {
    if (confirm(`Delete your ${s} thesis?`)) {
      await api(`/api/journal/${s}`, "DELETE");
      load();
    }
  };
  const rep = Object.fromEntries((d?.report?.rows || []).map((r) => [r.symbol, r]));
  const R = d?.report;

  return (
    <section className="card jr">
      <h2>
        <span className="ic">✎</span>Decision journal
        <span className="r">
          <button className="btn sm acc" onClick={() => setF(f ? null : BLANK)}>
            {f ? "Close" : "New thesis"}
          </button>
        </span>
      </h2>
      {R?.scored > 0 && (
        <div className="jr-sum">
          <div>
            <b>
              {R.beat}/{R.scored}
            </b>
            <span className="dim s"> beat the S&P since written</span>
          </div>
          <div>
            <b className={R.avg_vs_bench >= 0 ? "up" : "down"}>{pct(R.avg_vs_bench)}</b>
            <span className="dim s"> avg vs S&P</span>
          </div>
          {Object.entries(R.by_conviction).map(([k, v]) => (
            <div key={k}>
              <b className={v >= 0 ? "up" : "down"}>{pct(v)}</b>
              <span className="dim s"> at conviction {k}</span>
            </div>
          ))}
        </div>
      )}
      {!!d?.missing?.length && !f && (
        <div className="jr-miss dim s">
          No thesis yet:{" "}
          {d.missing.map((s) => (
            <button key={s} className="chip" onClick={() => setF({ ...BLANK, symbol: s })}>
              {s}
            </button>
          ))}
        </div>
      )}
      {f && (
        <form className="jr-form" onSubmit={save}>
          <div className="jr-r">
            <input
              placeholder="Symbol"
              value={f.symbol}
              onChange={(e) => setF({ ...f, symbol: e.target.value.toUpperCase() })}
              style={{ width: 90 }}
            />
            <select value={f.horizon} onChange={(e) => setF({ ...f, horizon: e.target.value })}>
              {["3m", "6m", "1y", "3y", "5y+"].map((h) => (
                <option key={h}>{h}</option>
              ))}
            </select>
            <label className="dim s">
              Conviction
              <input
                type="range"
                min="1"
                max="5"
                value={f.conviction}
                onChange={(e) => setF({ ...f, conviction: e.target.value })}
              />{" "}
              {f.conviction}/5
            </label>
          </div>
          <textarea
            rows={3}
            placeholder="Why I own it (the thesis)"
            value={f.thesis}
            onChange={(e) => setF({ ...f, thesis: e.target.value })}
          />
          <textarea
            rows={2}
            placeholder="I'd sell if…"
            value={f.sell_if}
            onChange={(e) => setF({ ...f, sell_if: e.target.value })}
          />
          <div className="jr-r">
            <button className="btn sm acc">Save</button>
            {rep[f.symbol] && (
              <label className="dim s">
                <input
                  type="checkbox"
                  checked={f.status === "closed"}
                  onChange={(e) => setF({ ...f, status: e.target.checked ? "closed" : "active" })}
                />{" "}
                I sold (close it)
              </label>
            )}
            {err && <span className="down s">{err}</span>}
          </div>
        </form>
      )}
      {d && !d.entries.length && !f && (
        <div className="empty">Write down why you own something. The dashboard will hold you to it.</div>
      )}
      {(d?.entries || []).map((e) => {
        const r = rep[e.symbol] || {};
        const last = (e.checks || []).slice(-1)[0];
        return (
          <div key={e.symbol} className={`jr-row ${e.status}`}>
            <div className="jr-h" onClick={() => setOpen(open === e.symbol ? null : e.symbol)}>
              <b>{e.symbol}</b>
              <span className="dim s">
                {"●".repeat(e.conviction)}
                {"○".repeat(5 - e.conviction)} · {e.horizon} · since {e.created?.slice(0, 10)}
              </span>
              <span className="r s">
                <span className={r.return_pct >= 0 ? "up" : "down"}>{pct(r.return_pct)}</span>
                <span className="dim"> vs S&P {pct(r.bench_pct)}</span>
                {last && <span className={`jr-v ${VERD[last.verdict]}`}>{last.verdict}</span>}
              </span>
            </div>
            <div className="jr-th">{e.thesis}</div>
            {open === e.symbol && (
              <div className="jr-more">
                {e.sell_if && (
                  <div className="s">
                    <span className="dim">Sell if:</span> {e.sell_if}
                  </div>
                )}
                {(e.checks || [])
                  .slice(-6)
                  .reverse()
                  .map((c) => (
                    <div key={c.key} className="s">
                      <span className={`jr-v ${VERD[c.verdict]}`}>{c.verdict}</span> {c.event}{" "}
                      <span className="dim">
                        — {c.why} ({c.at.slice(0, 10)})
                      </span>
                    </div>
                  ))}
                <div className="jr-r">
                  <button className="btn sm" onClick={() => setF({ ...BLANK, ...e })}>
                    Edit
                  </button>
                  <button className="link down" onClick={() => del(e.symbol)}>
                    Delete
                  </button>
                </div>
              </div>
            )}
          </div>
        );
      })}
      {R && (
        <div className="dim s jr-foot">
          Returns as of{" "}
          {new Date(R.asof).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}.
          Read-only; nothing trades.
        </div>
      )}
    </section>
  );
}
