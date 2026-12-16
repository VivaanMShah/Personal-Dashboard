"use client";
// Options thesis card: "NVDA to 160 by March" -> expected move, implied vol, odds the market prices for it, and the nearest contract.
// Data: /api/options/thesis (agent/invest/options.py), delayed yfinance quotes. Information only, not advice.
import { useState } from "react";
import { api } from "../shared/api";

function Curve({ r }) {
  const W = 520,
    H = 120,
    pts = r.curve;
  const x0 = pts[0][0],
    x1 = pts[pts.length - 1][0];
  const X = (x) => ((x - x0) / (x1 - x0)) * W;
  const path = pts
    .map(([x, y], i) => `${i ? "L" : "M"}${X(x).toFixed(1)},${(H - 8 - y * (H - 20)).toFixed(1)}`)
    .join("");
  const tgt = Math.min(Math.max(r.target, x0), x1);
  const shade = pts.filter(([x]) => (r.target >= r.spot ? x >= r.target : x <= r.target));
  const area = shade.length
    ? `M${X(shade[0][0])},${H - 8}` +
      shade.map(([x, y]) => `L${X(x).toFixed(1)},${(H - 8 - y * (H - 20)).toFixed(1)}`).join("") +
      `L${X(shade[shade.length - 1][0])},${H - 8}Z`
    : "";
  return (
    <svg
      viewBox={`0 0 ${W} ${H + 14}`}
      className="th-curve"
      role="img"
      aria-label="Price distribution the options imply at expiry"
    >
      <rect
        x={X(r.range[0])}
        y="4"
        width={Math.max(0, X(r.range[1]) - X(r.range[0]))}
        height={H - 12}
        className="th-band"
      />
      <path d={area} className="th-area" />
      <path d={path} className="th-line" />
      <line x1={X(r.spot)} x2={X(r.spot)} y1="4" y2={H - 8} className="th-spot" />
      <line x1={X(tgt)} x2={X(tgt)} y1="4" y2={H - 8} className="th-tgt" />
      <text x={X(r.spot)} y={H + 10} textAnchor="middle" className="th-lbl">
        now ${r.spot}
      </text>
      <text x={X(tgt)} y="14" textAnchor={X(tgt) > W - 60 ? "end" : "start"} dx="4" className="th-lbl acc">
        target ${r.target}
      </text>
    </svg>
  );
}

export default function Thesis() {
  const [q, setQ] = useState({ symbol: "", target: "", by: "" });
  const [r, setR] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const go = async (e) => {
    e.preventDefault();
    setErr("");
    setBusy(true);
    try {
      setR(await api(`/api/options/thesis?symbol=${encodeURIComponent(q.symbol)}&target=${+q.target}&by=${q.by}`));
    } catch (x) {
      setErr(x.message);
      setR(null);
    }
    setBusy(false);
  };
  const asof =
    r &&
    new Date(r.quote_at).toLocaleString([], {
      month: "short",
      day: "numeric",
      year: "numeric",
      hour: "numeric",
      minute: "2-digit",
    });

  return (
    <section className="card th">
      <h2>
        <span className="ic">◔</span>Options thesis
      </h2>
      <form className="th-q" onSubmit={go}>
        <span className="dim">I think</span>
        <input
          placeholder="NVDA"
          value={q.symbol}
          onChange={(e) => setQ({ ...q, symbol: e.target.value.toUpperCase() })}
          style={{ width: 80 }}
          required
        />
        <span className="dim">goes to $</span>
        <input
          type="number"
          step="any"
          placeholder="160"
          value={q.target}
          onChange={(e) => setQ({ ...q, target: e.target.value })}
          style={{ width: 90 }}
          required
        />
        <span className="dim">by</span>
        <input type="date" value={q.by} onChange={(e) => setQ({ ...q, by: e.target.value })} />
        <button className="btn sm acc" disabled={busy}>
          {busy ? "…" : "Price it"}
        </button>
      </form>
      {err && <div className="down s">{err}</div>}
      {!r && !err && <div className="empty">See what the options market already prices for your idea.</div>}
      {r && (
        <>
          <div className="th-head">
            <b>{r.symbol}</b> needs{" "}
            <b className={r.needed_pct >= 0 ? "up" : "down"}>
              {r.needed_pct > 0 ? "+" : ""}
              {r.needed_pct}%
            </b>{" "}
            by {r.expiry} ({r.days} days). The market prices about{" "}
            <b>{r.target >= r.spot ? r.prob_above : r.prob_below}%</b> odds of finishing{" "}
            {r.target >= r.spot ? "above" : "below"} ${r.target}.
          </div>
          <Curve r={r} />
          <div className="th-grid">
            <div>
              <div className="k">Expected move</div>
              <div className="v">
                ±${r.expected_move} <span className="dim s">({r.expected_move_pct}%)</span>
              </div>
            </div>
            <div>
              <div className="k">Range (1 move)</div>
              <div className="v">
                ${r.range[0]}–${r.range[1]}
              </div>
            </div>
            <div>
              <div className="k">Implied vol</div>
              <div className="v">
                {r.iv_atm}% <span className="dim s">ATM</span>
              </div>
            </div>
            <div>
              <div className="k">Your move</div>
              <div className="v">
                {r.needed_vs_move ?? "—"}× <span className="dim s">the priced move</span>
              </div>
            </div>
          </div>
          <div className="th-c s">
            Nearest {r.contract.type}: <b>${r.contract.strike}</b> · bid {r.contract.bid ?? "—"} / ask{" "}
            {r.contract.ask ?? "—"} · mid {r.contract.mid ?? "—"} · break-even <b>${r.contract.breakeven ?? "—"}</b> ·
            OI {r.contract.open_interest.toLocaleString()} · vol {r.contract.volume.toLocaleString()}
          </div>
          <div className="dim s">
            Quotes as of {asof} (delayed). {r.note}
          </div>
        </>
      )}
    </section>
  );
}
