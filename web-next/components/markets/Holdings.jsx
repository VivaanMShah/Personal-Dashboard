"use client";
// Portfolio: your Robinhood positions (data/holdings.json) priced live. Read-only: nothing here trades.
import { useEffect, useState } from "react";
import { api } from "../shared/api";

const COLORS = ["#6366f1", "#14b8a6", "#f59e0b", "#ec4899", "#0ea5e9", "#84cc16", "#a855f7", "#f97316", "#64748b"];
const usd = (v, cents = true) =>
  v == null
    ? "—"
    : v.toLocaleString(undefined, {
        style: "currency",
        currency: "USD",
        minimumFractionDigits: cents ? 2 : 0,
        maximumFractionDigits: cents ? 2 : 0,
      });
const signed = (v, fmt) => (v == null ? "—" : `${v >= 0 ? "+" : "−"}${fmt(Math.abs(v))}`);
const pct = (v) => signed(v, (x) => `${x.toFixed(2)}%`);
const cls = (v) => (v == null ? "" : v >= 0 ? "up" : "down");

function ago(at) {
  if (!at) return "";
  const d = new Date(at);
  const m = Math.round((Date.now() - d) / 6e4);
  if (m < 60) return m < 1 ? "just now" : `${m} min ago`;
  if (m < 1440) return `${Math.round(m / 60)}h ago`;
  return d.toLocaleDateString([], { month: "short", day: "numeric" });
}

function Editor({ rows, onCancel, onSaved }) {
  const [list, setList] = useState(() =>
    rows.map((r) => ({
      symbol: r.symbol,
      shares: String(r.shares),
      avg_cost: r.avg_cost == null ? "" : String(r.avg_cost),
    })),
  );
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const set = (i, k, v) => setList((xs) => xs.map((x, j) => (j === i ? { ...x, [k]: v } : x)));
  const save = async () => {
    setBusy(true);
    setErr("");
    try {
      const out = await api("/api/holdings", "PUT", {
        positions: list
          .filter((x) => x.symbol.trim())
          .map((x) => ({ symbol: x.symbol, shares: x.shares, avg_cost: x.avg_cost })),
      });
      onSaved(out);
    } catch (e) {
      setErr(String(e.message || e));
      setBusy(false);
    }
  };
  return (
    <div className="pf-edit">
      <div className="pf-erow head">
        <span>Symbol</span>
        <span>Shares</span>
        <span>Avg cost</span>
        <span />
      </div>
      {list.map((x, i) => (
        <div className="pf-erow" key={i}>
          <input
            className="input"
            value={x.symbol}
            onChange={(e) => set(i, "symbol", e.target.value.toUpperCase())}
            placeholder="AAPL"
          />
          <input
            className="input"
            value={x.shares}
            inputMode="decimal"
            onChange={(e) => set(i, "shares", e.target.value)}
          />
          <input
            className="input"
            value={x.avg_cost}
            inputMode="decimal"
            onChange={(e) => set(i, "avg_cost", e.target.value)}
            placeholder="optional"
          />
          <button className="x" title="Remove" onClick={() => setList((xs) => xs.filter((_, j) => j !== i))}>
            ✕
          </button>
        </div>
      ))}
      <button className="btn sm" onClick={() => setList((xs) => [...xs, { symbol: "", shares: "", avg_cost: "" }])}>
        + Add position
      </button>
      {err && <div className="tk-err">{err}</div>}
      <div className="pf-eact">
        <button className="btn sm" onClick={onCancel}>
          Cancel
        </button>
        <button className="btn sm acc" onClick={save} disabled={busy}>
          {busy ? "Saving…" : "Save"}
        </button>
      </div>
    </div>
  );
}

export default function Holdings() {
  const [H, setH] = useState(null);
  const [hide, setHide] = useState(false);
  const [editing, setEditing] = useState(false);
  const [view, setView] = useState("today"); // today | total

  const load = () =>
    api("/api/holdings")
      .then(setH)
      .catch(() => setH({ positions: [], error: "Server offline" }));
  useEffect(() => {
    try {
      setHide(localStorage.getItem("pf-hide") === "1");
      setView(localStorage.getItem("pf-view") || "today");
    } catch {}
    load();
    const t = setInterval(load, 60000);
    return () => clearInterval(t);
  }, []);
  const toggleHide = () =>
    setHide((h) => {
      try {
        localStorage.setItem("pf-hide", h ? "0" : "1");
      } catch {}
      return !h;
    });
  const pickView = (v) => {
    setView(v);
    try {
      localStorage.setItem("pf-view", v);
    } catch {}
  };
  const money = (v, c) => (hide ? "•••••" : usd(v, c));
  const smoney = (v) => (hide ? "•••" : signed(v, (x) => usd(x)));

  if (!H)
    return (
      <section className="card pf">
        <h2>
          <span className="ic">◔</span>Portfolio
        </h2>
        <div className="empty">Loading…</div>
      </section>
    );
  const T = H.totals;
  const rows = H.positions || [];

  return (
    <section className="card pf">
      <h2>
        <span className="ic">◔</span>Portfolio
        <span className="r">
          {H.source && (
            <span className="pf-src" title={`${H.account || ""} · synced ${ago(H.synced_at)}`}>
              {H.source}
            </span>
          )}
          <button
            className="cz-b"
            onClick={toggleHide}
            title={hide ? "Show amounts" : "Hide amounts"}
            aria-pressed={hide}
          >
            {hide ? "◌" : "◉"}
          </button>
          {!editing && (
            <button className="cz-b" onClick={() => setEditing(true)} title="Edit positions">
              ✎
            </button>
          )}
        </span>
      </h2>

      {editing ? (
        <Editor
          rows={rows}
          onCancel={() => setEditing(false)}
          onSaved={(d) => {
            setH(d);
            setEditing(false);
          }}
        />
      ) : !rows.length ? (
        <div className="empty">No positions. Add them with ✎.</div>
      ) : (
        <>
          <div className="pf-hero">
            <div>
              <div className="pf-k">Value</div>
              <div className="pf-v" title={H.asof ? `Prices as of ${H.asof}` : ""}>
                {money(T?.value)}
              </div>
            </div>
            <div className="pf-pl">
              <div className={cls(T?.day_pl)}>
                <b>{smoney(T?.day_pl)}</b> <span>{pct(T?.day_pct)}</span>
                <i>today</i>
              </div>
              {T?.total_pl != null && (
                <div className={cls(T.total_pl)}>
                  <b>{smoney(T.total_pl)}</b> <span>{pct(T.total_pct)}</span>
                  <i>all time</i>
                </div>
              )}
            </div>
          </div>

          <div className="pf-bar" aria-label="Allocation">
            {rows
              .filter((r) => r.weight)
              .map((r, i) => (
                <i
                  key={r.symbol}
                  style={{ width: `${r.weight}%`, background: COLORS[i % COLORS.length] }}
                  title={`${r.symbol} ${r.weight}%`}
                />
              ))}
          </div>

          <div className="pf-head">
            <span>Position</span>
            <div className="seg sm">
              <button className={view === "today" ? "on" : ""} onClick={() => pickView("today")}>
                Today
              </button>
              <button className={view === "total" ? "on" : ""} onClick={() => pickView("total")}>
                Total
              </button>
            </div>
          </div>
          <div className="pf-rows">
            {rows.map((r, i) => {
              const v = view === "today" ? [r.day_pl, r.day_pct] : [r.total_pl, r.total_pct];
              return (
                <a
                  key={r.symbol}
                  className="pf-row"
                  href={`#heatmap?t=${encodeURIComponent(r.symbol)}`}
                  title={`Open ${r.symbol} chart`}
                >
                  <i className="pf-dot" style={{ background: COLORS[i % COLORS.length] }} />
                  <div className="pf-nm">
                    <b>{r.symbol}</b>
                    <span>{hide ? `${r.weight ?? "—"}%` : `${+r.shares.toFixed(4)} sh`}</span>
                  </div>
                  <div className="pf-px">
                    <b>{money(r.value)}</b>
                    <span>{r.price != null ? usd(r.price) : "no quote"}</span>
                  </div>
                  <div className={`pf-chg ${cls(v[1])}`}>
                    <b>{pct(v[1])}</b>
                    <span>{smoney(v[0])}</span>
                  </div>
                </a>
              );
            })}
          </div>
          <div className="pf-foot">
            {!!H.cash && <span>Cash {money(H.cash)}</span>}
            {H.error && <span className="down">{H.error}</span>}
          </div>
        </>
      )}
    </section>
  );
}
