"use client";
// Side panel for one ticker: chart, range picker, indicators, 52-week range, list membership. Data: /api/heatmap/history.
import { useEffect, useMemo, useState } from "react";
import { api, fmtDate } from "../shared/api";
import { usePrefs } from "../shared/prefs";
import PriceChart, { RANGES } from "./PriceChart";
import { HM_DEFAULTS, fmtNum, fmtPct, fmtVol } from "./lib";

let catalogCache = null;
const loadCatalog = () =>
  (catalogCache ||= api("/api/heatmap/indicators").catch((e) => {
    catalogCache = null;
    throw e;
  }));

function Stat({ k, v, cls, sub }) {
  return (
    <div className="sp-stat">
      <div className="k">{k}</div>
      <div className={`v ${cls || ""}`}>{v}</div>
      {sub && <div className="sub">{sub}</div>}
    </div>
  );
}

const sign = (v) => ((v ?? 0) >= 0 ? "up" : "down");

export default function StockPanel({ symbol, onClose, lists, order, onNav, onListsChanged }) {
  const { prefs, update } = usePrefs();
  const hm = { ...HM_DEFAULTS, ...(prefs.heatmap || {}) };
  const setHm = (patch) => update((p) => ({ heatmap: { ...HM_DEFAULTS, ...(p.heatmap || {}), ...patch } }));

  const [catalog, setCatalog] = useState(null);
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(false);
  const [hover, setHover] = useState(null);
  const [pickInd, setPickInd] = useState(false);
  const [listBusy, setListBusy] = useState("");

  const selected = hm.indicators || catalog?.defaults || [];
  const open = !!symbol;

  useEffect(() => {
    loadCatalog()
      .then(setCatalog)
      .catch(() => {});
  }, []);

  // fetch history when the stock or the indicator set changes; keep the old chart up while loading
  useEffect(() => {
    if (!symbol || !catalog) return;
    let live = true;
    setLoading(true);
    setErr("");
    api(`/api/heatmap/history/${encodeURIComponent(symbol)}?ind=${selected.join(",")}`)
      .then((d) => live && setData(d))
      .catch((e) => live && (setErr(e.message), setData(null)))
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
  }, [symbol, catalog, selected.join(",")]);

  useEffect(() => {
    if (!symbol) {
      setData(null);
      setPickInd(false);
    }
    setHover(null);
  }, [symbol]);

  // Esc closes, ←/→ step through the heatmap's tiles
  const idx = order.indexOf(symbol);
  useEffect(() => {
    if (!open) return;
    const key = (e) => {
      if (e.target.closest?.("input, textarea")) return;
      if (e.key === "Escape") onClose();
      else if (e.key === "ArrowRight" && idx >= 0 && idx < order.length - 1) onNav(order[idx + 1]);
      else if (e.key === "ArrowLeft" && idx > 0) onNav(order[idx - 1]);
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [open, idx, order]);

  const toggleList = async (name) => {
    setListBusy(name);
    try {
      const cur = (await api("/api/market/lists")).lists;
      const next = cur.map((l) =>
        l.name !== name
          ? l
          : {
              ...l,
              symbols: l.symbols.includes(symbol) ? l.symbols.filter((s) => s !== symbol) : [...l.symbols, symbol],
            },
      );
      await api("/api/market/lists", "PUT", { lists: next });
      onListsChanged();
    } catch (e) {
      alert(e.message);
    } finally {
      setListBusy("");
    }
  };

  const toggleInd = (k) =>
    setHm({ indicators: selected.includes(k) ? selected.filter((x) => x !== k) : [...selected, k] });

  const s = data?.symbol === symbol ? data.stats : null;
  const shown = hover && s ? hover : null; // crosshair readout replaces the headline price
  const legend = useMemo(() => Object.entries(data?.indicators || {}), [data]);
  const rangePos = s && s.high_52w > s.low_52w ? ((s.price - s.low_52w) / (s.high_52w - s.low_52w)) * 100 : 50;
  const rsiNote = s?.rsi14 == null ? "" : s.rsi14 >= 70 ? "overbought" : s.rsi14 <= 30 ? "oversold" : "neutral";

  return (
    <>
      <div className={`cz-veil ${open ? "open" : ""}`} onClick={onClose} />
      <aside
        className={`sp-panel ${open ? "open" : ""}`}
        aria-hidden={!open}
        aria-label={symbol ? `${symbol} details` : undefined}
      >
        <header className="sp-head">
          <div style={{ minWidth: 0 }}>
            <div className="sp-sym">
              {symbol}
              {data?.sector && data.symbol === symbol && <span className="chip">{data.sector}</span>}
            </div>
            <div className="dim sp-name">{data?.symbol === symbol ? data.name : " "}</div>
          </div>
          <span style={{ flex: 1 }} />
          <div className="sp-nav">
            <button
              className="cz-b"
              disabled={idx <= 0}
              onClick={() => onNav(order[idx - 1])}
              title="Previous tile (←)"
            >
              ‹
            </button>
            <button
              className="cz-b"
              disabled={idx < 0 || idx >= order.length - 1}
              onClick={() => onNav(order[idx + 1])}
              title="Next tile (→)"
            >
              ›
            </button>
            <button className="cz-b" onClick={onClose} title="Close (Esc)">
              ✕
            </button>
          </div>
        </header>

        <div className="sp-body">
          {err && <div className="empty">{err}</div>}
          {!s && !err && (
            <>
              <div className="skel" style={{ height: 56 }} />
              <div className="skel" style={{ height: 380 }} />
            </>
          )}

          {s && (
            <>
              <div className="sp-price">
                {shown ? (
                  <>
                    <span className="big mono">{fmtNum(shown.close)}</span>
                    <span className="dim mono sp-ohlc">
                      {fmtDate(shown.time + "T12:00")} · O {fmtNum(shown.open)} H {fmtNum(shown.high)} L{" "}
                      {fmtNum(shown.low)} · Vol {fmtVol(shown.volume)}
                    </span>
                  </>
                ) : (
                  <>
                    <span className="big mono">{fmtNum(s.price)}</span>
                    <span className={`chg ${sign(s.change)}`}>
                      {s.change >= 0 ? "+" : ""}
                      {fmtNum(s.change)} ({fmtPct(s.change_pct)})
                    </span>
                    <span className="dim">
                      as of {fmtDate(s.asof + "T12:00")}
                      {loading ? " · updating…" : ""}
                    </span>
                  </>
                )}
              </div>

              <div className="sp-lists">
                <span className="dim">In lists</span>
                {lists.map((l) => {
                  const on = l.symbols.includes(symbol);
                  return (
                    <button
                      key={l.name}
                      className={`hm-chip ${on ? "on" : ""}`}
                      disabled={!!listBusy}
                      onClick={() => toggleList(l.name)}
                      title={on ? `Remove from ${l.name}` : `Add to ${l.name}`}
                    >
                      {listBusy === l.name ? "…" : on ? "✓" : "+"} {l.name}
                    </button>
                  );
                })}
              </div>

              <div className="sp-bar">
                <div className="seg">
                  {Object.keys(RANGES).map((r) => (
                    <button key={r} className={hm.range === r ? "on" : ""} onClick={() => setHm({ range: r })}>
                      {r}
                    </button>
                  ))}
                </div>
                <span style={{ flex: 1 }} />
                <button
                  className={`btn sm ${pickInd ? "acc" : ""}`}
                  onClick={() => setPickInd((x) => !x)}
                  aria-expanded={pickInd}
                >
                  Indicators <span className="mono">{selected.length}</span>
                </button>
              </div>

              {pickInd && catalog && (
                <div className="sp-ind">
                  {catalog.groups.map((g) => (
                    <div key={g.label} className="sp-ind-g">
                      <div className="cz-sub">{g.label}</div>
                      <div className="sp-ind-row">
                        {g.items.map((k) => (
                          <button
                            key={k}
                            className={`sp-ind-chip ${selected.includes(k) ? "on" : ""}`}
                            onClick={() => toggleInd(k)}
                          >
                            <i style={{ background: catalog.specs[k].color }} />
                            {catalog.specs[k].label}
                          </button>
                        ))}
                      </div>
                    </div>
                  ))}
                  <button className="btn sm" onClick={() => setHm({ indicators: null })}>
                    Reset to defaults
                  </button>
                </div>
              )}

              {!!legend.length && (
                <div className="sp-legend">
                  {legend.map(([k, i]) => (
                    <button key={k} title={`Remove ${i.label}`} onClick={() => toggleInd(k)}>
                      <i style={{ background: i.color }} />
                      {i.label}
                      <span>✕</span>
                    </button>
                  ))}
                </div>
              )}

              <PriceChart data={data} range={hm.range} onHover={setHover} />

              <div className="sp-stats">
                <Stat k="Open" v={fmtNum(s.open)} />
                <Stat k="Day range" v={`${fmtNum(s.low)} – ${fmtNum(s.high)}`} />
                <Stat k="Prev close" v={fmtNum(s.prev_close)} />
                <Stat
                  k="Volume"
                  v={fmtVol(s.volume)}
                  sub={s.avg_volume ? `${Math.round((s.volume / s.avg_volume) * 100)}% of 30d avg` : ""}
                />
                <div className="sp-stat wide">
                  <div className="k">52-week range</div>
                  <div className="hm-range">
                    <span className="mono">{fmtNum(s.low_52w)}</span>
                    <i>
                      <b style={{ left: `${rangePos}%` }} />
                    </i>
                    <span className="mono">{fmtNum(s.high_52w)}</span>
                  </div>
                </div>
                <Stat
                  k="RSI 14"
                  v={s.rsi14 ?? "—"}
                  sub={rsiNote}
                  cls={rsiNote === "overbought" ? "down" : rsiNote === "oversold" ? "up" : ""}
                />
                <Stat k="vs SMA 50" v={fmtPct(s.vs_sma50)} cls={sign(s.vs_sma50)} />
                <Stat k="vs SMA 200" v={fmtPct(s.vs_sma200)} cls={sign(s.vs_sma200)} />
                <Stat k="YTD" v={fmtPct(s.chg_ytd)} cls={sign(s.chg_ytd)} />
                <Stat k="1 year" v={fmtPct(s.chg_1y)} cls={sign(s.chg_1y)} />
              </div>
              <div className="dim" style={{ fontSize: 12, textAlign: "center", marginTop: 4 }}>
                ← → to step through tiles · Esc to close · Prices from Yahoo Finance, daily bars
              </div>
            </>
          )}
        </div>
      </aside>
    </>
  );
}
