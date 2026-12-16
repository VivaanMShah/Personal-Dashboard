"use client";
// Signal lab: build a rule from indicators (no code), backtest it on your tickers vs SPY and a random baseline, then run it live.
// Data: /api/signals (agent/invest/signals.py). Paper only.
import { useEffect, useState } from "react";
import { api } from "../shared/api";

const START = {
  name: "",
  when: [
    { a: "rsi14", op: "<", b: "30" },
    { a: "close", op: ">", b: "sma200" },
  ],
  hold: 10,
  symbols: "",
};
const pct = (x) => (x == null ? "—" : `${x > 0 ? "+" : ""}${(+x).toFixed(2)}%`);

function Stat({ k, s }) {
  return (
    <div>
      <div className="k">{k}</div>
      <div className="v">{pct(s?.avg)}</div>
      <div className="dim s">
        {s?.n ?? 0} trades · {s?.win ?? "—"}% win
      </div>
    </div>
  );
}

export default function Signals() {
  const [meta, setMeta] = useState(null);
  const [r, setR] = useState(START);
  const [bt, setBt] = useState(null);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const load = () =>
    api("/api/signals")
      .then(setMeta)
      .catch(() => {});
  useEffect(() => {
    load();
  }, []);

  const body = () => ({
    name: r.name || "Untitled rule",
    hold: +r.hold,
    symbols: r.symbols.split(/[\s,]+/).filter(Boolean),
    when: r.when.map((c) => ({ ...c, b: isNaN(+c.b) || c.b === "" ? c.b : +c.b })),
  });
  const run = async (save) => {
    setErr("");
    setBusy(save ? "save" : "test");
    try {
      if (save) {
        await api("/api/signals", "POST", { ...body(), live: true });
        load();
      } else setBt(await api("/api/signals/backtest", "POST", body()));
    } catch (x) {
      setErr(x.message);
    }
    setBusy("");
  };
  const set = (i, k, v) => setR({ ...r, when: r.when.map((c, j) => (j === i ? { ...c, [k]: v } : c)) });
  const ind = meta?.indicators || ["close", "rsi14", "sma50", "sma200"];
  const ops = meta?.ops || ["<", ">"];

  return (
    <section className="card sg">
      <h2>
        <span className="ic">⌁</span>Signal lab
      </h2>
      <div className="sg-b">
        <input
          className="sg-n"
          placeholder="Rule name (e.g. RSI dip in an uptrend)"
          value={r.name}
          onChange={(e) => setR({ ...r, name: e.target.value })}
        />
        {r.when.map((c, i) => (
          <div key={i} className="sg-c">
            <span className="dim s">{i ? "and" : "when"}</span>
            <select value={c.a} onChange={(e) => set(i, "a", e.target.value)}>
              {ind.map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
            <select value={c.op} onChange={(e) => set(i, "op", e.target.value)}>
              {ops.map((x) => (
                <option key={x} value={x}>
                  {x.replace("_", " ")}
                </option>
              ))}
            </select>
            <input list="sg-ind" value={c.b} onChange={(e) => set(i, "b", e.target.value)} style={{ width: 90 }} />
            <button
              className="link dim"
              onClick={() => setR({ ...r, when: r.when.filter((_, j) => j !== i) })}
              aria-label="Remove condition"
            >
              ✕
            </button>
          </div>
        ))}
        <datalist id="sg-ind">
          {ind.map((x) => (
            <option key={x} value={x} />
          ))}
        </datalist>
        <div className="sg-c">
          {r.when.length < 6 && (
            <button className="link" onClick={() => setR({ ...r, when: [...r.when, { a: "ret5", op: "<", b: "-5" }] })}>
              + condition
            </button>
          )}
          <span className="dim s">hold</span>
          <input
            type="number"
            min="1"
            max="120"
            value={r.hold}
            onChange={(e) => setR({ ...r, hold: e.target.value })}
            style={{ width: 60 }}
          />
          <span className="dim s">days on</span>
          <input
            placeholder={(meta?.default_symbols || []).join(" ") || "your holdings"}
            value={r.symbols}
            onChange={(e) => setR({ ...r, symbols: e.target.value.toUpperCase() })}
            style={{ flex: 1, minWidth: 120 }}
          />
        </div>
        <div className="sg-c">
          <button className="btn sm" disabled={!!busy} onClick={() => run(false)}>
            {busy === "test" ? "Testing…" : "Backtest"}
          </button>
          <button className="btn sm acc" disabled={!!busy || !r.name} onClick={() => run(true)}>
            {busy === "save" ? "…" : "Save + run live"}
          </button>
          {err && <span className="down s">{err}</span>}
        </div>
      </div>
      {bt && (
        <div className="sg-res">
          <div className="th-grid">
            <Stat k="Your signal" s={bt.signal} />
            <Stat k="Random entries" s={bt.baseline} />
            <Stat k="Signal vs SPY" s={bt.vs_bench} />
            <div>
              <div className="k">Edge vs random</div>
              <div className={`v ${bt.edge_vs_random >= 0 ? "up" : "down"}`}>{pct(bt.edge_vs_random)}</div>
              <div className="dim s">per trade</div>
            </div>
          </div>
          {bt.signal.n > 0 && bt.signal.n < 20 && (
            <div className="s down">Only {bt.signal.n} trades: too few to trust.</div>
          )}
          <div className="sg-tr">
            {bt.trades
              .slice(-12)
              .reverse()
              .map((t, i) => (
                <span key={i} className="chip s">
                  {t.symbol} {t.date} <b className={t.ret >= 0 ? "up" : "down"}>{pct(t.ret)}</b>
                </span>
              ))}
          </div>
          <div className="dim s">
            {bt.symbols.join(", ")} · daily data as of{" "}
            {new Date(bt.asof).toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" })}. {bt.note}
          </div>
        </div>
      )}
      {!!meta?.rules?.length && (
        <div className="sg-live">
          <div className="k">Live rules</div>
          {meta.rules.map((x) => (
            <div key={x.name} className="sg-row">
              <b>{x.name}</b>
              <span className="dim s">
                {x.when.map((c) => `${c.a} ${c.op.replace("_", " ")} ${c.b}`).join(" & ")} · {x.hold}d
              </span>
              <span className="r s">
                backtest {pct(x.backtest?.signal?.avg)} · live {x.live_stats.fired} fired, {x.live_stats.scored} scored,{" "}
                {pct(x.live_stats.avg)}{" "}
                <button
                  className="link down"
                  onClick={async () => {
                    if (confirm(`Delete ${x.name}?`)) {
                      await api(`/api/signals/${encodeURIComponent(x.name)}`, "DELETE");
                      load();
                    }
                  }}
                >
                  ✕
                </button>
              </span>
            </div>
          ))}
          <div className="dim s">
            Checked once a day after the close; a match sends an alert to #markets. Paper only.
          </div>
        </div>
      )}
    </section>
  );
}
