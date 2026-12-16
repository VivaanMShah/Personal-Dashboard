"use client";
// Heatmap: every ticker in your market lists as a treemap. Color by day/week/month, group by sector or list. Data: /api/heatmap.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, fmtDate } from "../shared/api";
import { usePrefs } from "../shared/prefs";
import StockPanel from "./StockPanel";
import { Spark } from "./PriceChart";
import { HM_DEFAULTS, fmtNum, fmtPct, fmtVol, layoutGroups } from "./lib";

// colour metric -> [label, tile field, % change at full colour]
const METRICS = { "1d": ["Day", "change_pct", 3], "5d": ["Week", "chg_5d", 6], "1m": ["Month", "chg_1m", 12] };
const ALL = "__all__";

/** Tile fill: neutral at 0, full up/down colour at ±cap. */
function tileStyle(v, cap) {
  if (v == null) return { background: "var(--tile-0)", color: "var(--dim)" };
  const t = Math.min(1, Math.abs(v) / cap);
  const pct = Math.round(18 + t * 82);
  return {
    background: `color-mix(in oklab, var(${v >= 0 ? "--tile-up" : "--tile-down"}) ${pct}%, var(--tile-0))`,
    color: t > 0.35 ? "#fff" : "var(--ink)",
  };
}

function ago(iso, now) {
  if (!iso) return "";
  const s = Math.max(0, Math.round((now - new Date(iso)) / 1000));
  return s < 10 ? "just now" : s < 60 ? `${s}s ago` : `${Math.round(s / 60)}m ago`;
}

const readHash = () => new URLSearchParams(window.location.hash.split("?")[1] || "").get("t");

export default function Heatmap() {
  const { prefs, update } = usePrefs();
  const hm = { ...HM_DEFAULTS, ...(prefs.heatmap || {}) };
  const set = (patch) => update((p) => ({ heatmap: { ...HM_DEFAULTS, ...(p.heatmap || {}), ...patch } }));

  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(Date.now());
  const [size, setSize] = useState({ w: 0, h: 0 });
  const [hover, setHover] = useState(null); // {tile, x, y}
  const [selected, setSelected] = useState(null);
  const [jump, setJump] = useState("");
  const [edit, setEdit] = useState(false); // jiggle mode: ✕ removes a tile, + adds a ticker
  const [gone, setGone] = useState(() => new Set()); // tiles popping out while the save runs
  const [adding, setAdding] = useState("");
  const [addTo, setAddTo] = useState("");
  const [editErr, setEditErr] = useState("");
  const [fresh, setFresh] = useState(() => new Set()); // just-added tickers pop in
  const [newList, setNewList] = useState(null); // name being typed for a new list, null when closed
  const boxRef = useRef(null);
  const press = useRef(null);

  const load = useCallback((force) => {
    setBusy(true);
    return api(`/api/heatmap${force ? "?force=true" : ""}`)
      .then((d) => {
        setData(d);
        setErr("");
      })
      .catch((e) => setErr(e.message))
      .finally(() => setBusy(false));
  }, []);

  // load, then poll every minute while the page is visible
  useEffect(() => {
    load(false);
    const t = setInterval(() => {
      if (document.visibilityState === "visible") load(false);
    }, 60000);
    const c = setInterval(() => setNow(Date.now()), 5000);
    return () => {
      clearInterval(t);
      clearInterval(c);
    };
  }, [load]);

  // new tickers get their sector looked up in the background: check back shortly instead of in a minute
  useEffect(() => {
    if (!data?.sectors_pending) return;
    const t = setTimeout(() => load(false), 6000);
    return () => clearTimeout(t);
  }, [data, load]);

  // #heatmap?t=NVDA opens a stock (links from the Markets card land here)
  useEffect(() => {
    const sync = () => setSelected(readHash());
    sync();
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, []);
  const open = (sym) => {
    setSelected(sym);
    history.replaceState(null, "", sym ? `#heatmap?t=${encodeURIComponent(sym)}` : "#heatmap");
  };

  useEffect(() => {
    const el = boxRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setSize({ w: e.contentRect.width, h: e.contentRect.height }));
    ro.observe(el);
    return () => ro.disconnect();
  }, [data]);

  const [label, key, cap] = METRICS[hm.metric] || METRICS["1d"];
  const lists = data?.lists || [];
  const listName = lists.some((l) => l.name === hm.list) ? hm.list : ALL;
  const tiles = useMemo(() => {
    if (!data) return [];
    const want = listName === ALL ? null : new Set(lists.find((l) => l.name === listName)?.symbols || []);
    return data.tiles.filter((t) => !want || want.has(t.symbol));
  }, [data, listName]);

  const layout = useMemo(() => {
    if (!tiles.length || !size.w || !size.h) return { groups: [], tiles: [] };
    const weights = tiles
      .map((t) => t.weight)
      .filter(Boolean)
      .sort((a, b) => a - b);
    const median = weights[Math.floor(weights.length / 2)] || 1;
    const groups = new Map();
    for (const t of tiles) {
      const g = hm.group === "list" ? (listName === ALL ? t.lists[0] : listName) : t.sector || "Unclassified";
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g).push({ ...t, value: hm.size === "equal" ? 1 : Math.max(1, t.weight || median) });
    }
    const order = hm.group === "list" ? lists.map((l) => l.name) : null;
    const arr = [...groups].map(([name, ts]) => ({ name, tiles: ts }));
    if (order) arr.sort((a, b) => order.indexOf(a.name) - order.indexOf(b.name));
    return layoutGroups(arr, size.w, size.h, { gap: size.w < 500 ? 2 : 4 });
  }, [tiles, size, hm.group, hm.size, listName]);

  // ---- add / remove tickers (edits data/market_lists.json, same as the Markets card) ----
  const editLists = async (fn) => {
    const cur = (await api("/api/market/lists")).lists;
    await api("/api/market/lists", "PUT", { lists: fn(cur) });
    await load(true);
  };
  const target = listName !== ALL ? listName : addTo || lists[lists.length - 1]?.name || "";
  const remove = async (t) => {
    setGone((g) => new Set(g).add(t.symbol));
    setEditErr("");
    try {
      // viewing one list: take it out of that list; viewing All: out of every list
      await editLists((ls) =>
        ls.map((l) =>
          listName === ALL || l.name === listName ? { ...l, symbols: l.symbols.filter((x) => x !== t.symbol) } : l,
        ),
      );
    } catch (e) {
      setEditErr(String(e.message || e));
    } finally {
      setGone((g) => {
        const n = new Set(g);
        n.delete(t.symbol);
        return n;
      });
    }
  };
  const add = async (e) => {
    e.preventDefault();
    const syms = adding
      .toUpperCase()
      .split(/[\s,]+/)
      .map((x) => x.trim())
      .filter(Boolean);
    if (!syms.length || !target) return;
    setEditErr("");
    try {
      await editLists((ls) =>
        ls.map((l) =>
          l.name === target ? { ...l, symbols: [...l.symbols, ...syms.filter((x) => !l.symbols.includes(x))] } : l,
        ),
      );
      setAdding("");
      setFresh(new Set(syms));
      setTimeout(() => setFresh(new Set()), 1200);
    } catch (x) {
      setEditErr(String(x.message || x));
    }
  };
  // ---- lists: make, rename, delete ----
  const makeList = async (e) => {
    e.preventDefault();
    const name = (newList || "").trim();
    if (!name) return setNewList(null);
    if (lists.some((l) => l.name.toLowerCase() === name.toLowerCase())) return setEditErr(`"${name}" already exists`);
    setEditErr("");
    try {
      await editLists((ls) => [...ls, { name, symbols: [] }]);
      setNewList(null);
      set({ list: name });
      setEdit(true); // straight into adding tickers
    } catch (x) {
      setEditErr(String(x.message || x));
    }
  };
  const renameList = async (old) => {
    const name = (window.prompt("Rename list", old) || "").trim();
    if (!name || name === old) return;
    try {
      await editLists((ls) => ls.map((l) => (l.name === old ? { ...l, name } : l)));
      set({ list: name });
    } catch (x) {
      setEditErr(String(x.message || x));
    }
  };
  const dropList = async (name) => {
    const l = lists.find((x) => x.name === name);
    if (l?.symbols.length && !window.confirm(`Delete "${name}" and its ${l.symbols.length} tickers?`)) return;
    try {
      await editLists((ls) => ls.filter((x) => x.name !== name));
      if (listName === name) set({ list: ALL });
    } catch (x) {
      setEditErr(String(x.message || x));
    }
  };
  // hold a tile ~half a second to start jiggling, like the iPhone home screen
  const holdStart = () => {
    clearTimeout(press.current);
    press.current = setTimeout(() => {
      press.current = "fired";
      setEdit(true);
      setHover(null);
    }, 550);
  };
  const holdEnd = () => {
    if (press.current !== "fired") clearTimeout(press.current);
  };
  useEffect(() => {
    if (!edit) return;
    const esc = (e) => e.key === "Escape" && setEdit(false);
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [edit]);

  // order for ←/→ in the stock panel: group by group, biggest first (how the eye reads the map)
  const order = useMemo(() => layout.tiles.map((t) => t.symbol), [layout]);
  const up = tiles.filter((t) => (t[key] ?? 0) > 0).length;
  const down = tiles.filter((t) => (t[key] ?? 0) < 0).length;

  const move = (e, t) => {
    const r = boxRef.current.getBoundingClientRect();
    setHover({ tile: t, x: e.clientX - r.left, y: e.clientY - r.top });
  };

  return (
    <>
      <section className="card hm">
        <div className="hm-top">
          <div className="hm-title">
            <h2 style={{ margin: 0 }}>
              <span className="ic">▦</span>Heatmap
            </h2>
            <span className="dim hm-breadth">
              <span className="up">▲ {up}</span> <span className="down">▼ {down}</span>
              {data?.asof && <> · as of {fmtDate(data.asof + "T12:00")}</>}
            </span>
          </div>
          <form
            className="hm-jump"
            onSubmit={(e) => {
              e.preventDefault();
              const s = jump.trim().toUpperCase();
              if (s) {
                open(s);
                setJump("");
              }
            }}
          >
            <input
              className="input"
              value={jump}
              onChange={(e) => setJump(e.target.value)}
              placeholder="Ticker…"
              aria-label="Look up a ticker"
            />
          </form>
          <button
            className={`btn sm ${edit ? "acc" : ""}`}
            onClick={() => {
              setEdit((v) => !v);
              setHover(null);
              setEditErr("");
            }}
          >
            {edit ? "Done" : "Edit"}
          </button>
          <button
            className="cz-b"
            onClick={() => load(true)}
            disabled={busy}
            title={`Refresh · updated ${ago(data?.updated, now)}`}
          >
            {busy ? <span className="spin" /> : "↻"}
          </button>
        </div>

        <div className="hm-controls">
          <div className="hm-lists">
            {[
              { name: ALL, label: "All" },
              ...lists.map((l) => ({ name: l.name, label: l.name, n: l.symbols.length })),
            ].map((l) => (
              <span key={l.name} className={`hm-chip-w ${edit && l.name !== ALL ? "jig" : ""}`}>
                <button
                  className={`hm-chip ${listName === l.name ? "on" : ""}`}
                  onClick={() => set({ list: l.name })}
                  onDoubleClick={() => edit && l.name !== ALL && renameList(l.name)}
                  title={edit && l.name !== ALL ? "Double-click to rename" : undefined}
                >
                  {l.label}
                  {l.n != null && <span>{l.n}</span>}
                </button>
                {edit && l.name !== ALL && lists.length > 1 && (
                  <button className="hm-x hm-lx" onClick={() => dropList(l.name)} aria-label={`Delete list ${l.name}`}>
                    ✕
                  </button>
                )}
              </span>
            ))}
            {newList === null ? (
              <button
                className="hm-chip hm-new"
                onClick={() => {
                  setNewList("");
                  setEditErr("");
                }}
                title="New list"
              >
                + List
              </button>
            ) : (
              <form className="hm-newf" onSubmit={makeList}>
                <input
                  className="input"
                  autoFocus
                  value={newList}
                  maxLength={40}
                  placeholder="List name"
                  onChange={(e) => setNewList(e.target.value)}
                  onBlur={(e) => !e.target.value.trim() && setNewList(null)}
                  onKeyDown={(e) => e.key === "Escape" && setNewList(null)}
                  aria-label="New list name"
                />
                {editErr && !edit && <span className="down hm-add-err">{editErr}</span>}
              </form>
            )}
          </div>
          <div className="hm-opts">
            <div className="hm-opt">
              <span>Color</span>
              <div className="seg">
                {Object.entries(METRICS).map(([k, [l]]) => (
                  <button key={k} className={hm.metric === k ? "on" : ""} onClick={() => set({ metric: k })}>
                    {l}
                  </button>
                ))}
              </div>
            </div>
            <div className="hm-opt">
              <span>Group</span>
              <div className="seg">
                {[
                  ["sector", "Sector"],
                  ["list", "List"],
                ].map(([k, l]) => (
                  <button key={k} className={hm.group === k ? "on" : ""} onClick={() => set({ group: k })}>
                    {l}
                  </button>
                ))}
              </div>
            </div>
            <div className="hm-opt">
              <span>Size</span>
              <div className="seg">
                {[
                  ["activity", "Activity"],
                  ["equal", "Equal"],
                ].map(([k, l]) => (
                  <button
                    key={k}
                    className={hm.size === k ? "on" : ""}
                    title={k === "activity" ? "Tile area follows dollar volume traded" : "All tiles the same size"}
                    onClick={() => set({ size: k })}
                  >
                    {l}
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>

        {edit && (
          <form className="hm-add" onSubmit={add}>
            <input
              className="input"
              autoFocus
              value={adding}
              onChange={(e) => setAdding(e.target.value)}
              placeholder="Add tickers: TSLA, AMD…"
              aria-label="Tickers to add"
            />
            {listName === ALL ? (
              <select
                className="input"
                value={target}
                onChange={(e) => setAddTo(e.target.value)}
                aria-label="Add to list"
              >
                {lists.map((l) => (
                  <option key={l.name}>{l.name}</option>
                ))}
              </select>
            ) : (
              <span className="hm-add-to">
                to <b>{listName}</b>
              </span>
            )}
            <button className="btn sm acc" disabled={!adding.trim() || busy}>
              + Add
            </button>
            <span className="sp" />
            <span className="hm-add-tip">Tap ✕ to remove</span>
            {editErr && <span className="down hm-add-err">{editErr}</span>}
          </form>
        )}
        {err && !data && <div className="empty">Couldn't load quotes: {err}</div>}
        {!data && !err && (
          <div className="hm-box">
            <div className="skel" style={{ height: "100%", marginTop: 0 }} />
          </div>
        )}
        {data && !tiles.length && (
          <div className="hm-box empty-state" style={{ display: "grid", placeItems: "center" }}>
            <div>
              <div className="orb">▦</div>This list is empty.
            </div>
          </div>
        )}
        {data && !!tiles.length && (
          <div className={`hm-box ${edit ? "jiggle" : ""}`} ref={boxRef} onMouseLeave={() => setHover(null)}>
            {layout.groups.map(
              (g) =>
                g.header && (
                  <div key={g.name} className="hm-group" style={{ left: g.x, top: g.y, width: g.w }}>
                    {g.name}
                  </div>
                ),
            )}
            {layout.tiles.map((t, i) => {
              const v = t[key];
              const m = Math.min(t.w, t.h);
              const fs = Math.max(10, Math.min(28, m / 3.6));
              return (
                <div
                  key={t.group + t.symbol}
                  role="button"
                  tabIndex={0}
                  className={`hm-tile ${selected === t.symbol ? "sel" : ""} ${gone.has(t.symbol) ? "gone" : ""} ${fresh.has(t.symbol) ? "fresh" : ""}`}
                  style={{
                    left: t.x,
                    top: t.y,
                    width: t.w,
                    height: t.h,
                    ...tileStyle(v, cap),
                    "--d": `${-((i * 137) % 300)}ms`,
                    "--a": i % 2 ? 1 : -1,
                  }}
                  onClick={() => {
                    if (press.current === "fired") {
                      press.current = null;
                      return;
                    }
                    if (!edit) open(t.symbol);
                  }}
                  onKeyDown={(e) => e.key === "Enter" && !edit && open(t.symbol)}
                  onPointerDown={holdStart}
                  onPointerUp={holdEnd}
                  onPointerLeave={holdEnd}
                  onMouseMove={(e) => !edit && move(e, t)}
                  aria-label={`${t.symbol} ${fmtPct(v)}`}
                >
                  {edit && (
                    <button
                      className="hm-x"
                      onClick={(e) => {
                        e.stopPropagation();
                        remove(t);
                      }}
                      title={`Remove ${t.symbol}`}
                      aria-label={`Remove ${t.symbol}`}
                    >
                      ✕
                    </button>
                  )}
                  {m > 30 && t.w > 44 && (
                    <span className="hm-in" style={{ fontSize: fs }}>
                      <b>{t.symbol.replace(/^\^/, "")}</b>
                      {m > 44 && (
                        <span className="hm-v" style={{ fontSize: Math.max(10, fs * 0.62) }}>
                          {fmtPct(v)}
                        </span>
                      )}
                      {m > 110 && t.w > 140 && (
                        <span className="hm-n" style={{ fontSize: Math.max(10, fs * 0.45) }}>
                          {t.name}
                        </span>
                      )}
                    </span>
                  )}
                </div>
              );
            })}
            {hover && <Tooltip h={hover} box={size} metricKey={key} />}
          </div>
        )}

        <div className="hm-legend">
          <span className="dim">{label} change</span>
          <span className="down mono">−{cap}%</span>
          <span className="hm-scale" />
          <span className="up mono">+{cap}%</span>
        </div>
      </section>

      <StockPanel
        symbol={selected}
        onClose={() => open(null)}
        lists={lists}
        order={order}
        onNav={(sym) => open(sym)}
        onListsChanged={() => load(true)}
      />
    </>
  );
}

function Tooltip({ h, box, metricKey }) {
  const t = h.tile;
  const W = 250,
    H = 190;
  const left = h.x + 16 + W > box.w ? Math.max(4, h.x - W - 16) : h.x + 16;
  const top = Math.min(Math.max(4, h.y - 20), Math.max(4, box.h - H));
  const rangePos = t.high > t.low ? ((t.price - t.low) / (t.high - t.low)) * 100 : 50;
  return (
    <div className="hm-tip" style={{ left, top, width: W }}>
      <div className="hm-tip-h">
        <b>{t.symbol}</b>
        <span className={`chg ${(t.change_pct ?? 0) >= 0 ? "up" : "down"}`}>{fmtPct(t.change_pct)}</span>
      </div>
      <div className="dim hm-tip-name">
        {t.name}
        {t.sector && t.sector !== "Unclassified" ? ` · ${t.sector}` : ""}
      </div>
      <div className="hm-tip-px mono">
        {fmtNum(t.price)}{" "}
        <span className={(t.change ?? 0) >= 0 ? "up" : "down"}>
          {(t.change ?? 0) >= 0 ? "+" : ""}
          {fmtNum(t.change)}
        </span>
      </div>
      <Spark data={t.spark} height={34} />
      <div className="hm-tip-row">
        <span>Week</span>
        <span className={(t.chg_5d ?? 0) >= 0 ? "up" : "down"}>{fmtPct(t.chg_5d)}</span>
        <span>Month</span>
        <span className={(t.chg_1m ?? 0) >= 0 ? "up" : "down"}>{fmtPct(t.chg_1m)}</span>
      </div>
      <div className="hm-range">
        <span className="mono">{fmtNum(t.low)}</span>
        <i>
          <b style={{ left: `${rangePos}%` }} />
        </i>
        <span className="mono">{fmtNum(t.high)}</span>
      </div>
      <div className="dim" style={{ fontSize: 11.5 }}>
        Volume {fmtVol(t.volume)} · in {t.lists.join(", ")}
      </div>
    </div>
  );
}
