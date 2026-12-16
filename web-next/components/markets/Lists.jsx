"use client";
// Markets card: your ticker lists with live quotes; add/remove tickers and lists. Data: /api/market/lists.
import { useEffect, useState } from "react";
import { api, fmtDate } from "../shared/api";

function Change({ v }) {
  const up = v >= 0;
  return (
    <span className={`chg ${up ? "up" : "down"}`}>
      {up ? "+" : ""}
      {v.toFixed(2)}%
    </span>
  );
}

/** One quote row. Click opens the stock in the Heatmap tab (chart + stats). */
function Row({ q }) {
  return (
    <a className="mk-row mk-link" href={`#heatmap?t=${encodeURIComponent(q.symbol)}`} title={`Open ${q.symbol} chart`}>
      <div className="nm">
        {q.name}
        {q.name !== q.symbol && <span>{q.symbol}</span>}
      </div>
      <div className="px">{q.price.toLocaleString(undefined, { maximumFractionDigits: 2 })}</div>
      <Change v={q.change_pct} />
    </a>
  );
}

function Editor({ initial, onCancel, onSaved, focusLast }) {
  const [lists, setLists] = useState(() =>
    initial.map((l) => ({ ...l, symbols: [...l.symbols], add: "", err: "", busy: false })),
  );
  const [err, setErr] = useState("");
  const [saving, setSaving] = useState(false);

  const set = (i, patch) => setLists((xs) => xs.map((l, j) => (j === i ? { ...l, ...patch } : l)));
  const move = (i, d) =>
    setLists((xs) => {
      const j = i + d;
      if (j < 0 || j >= xs.length) return xs;
      const c = [...xs];
      [c[i], c[j]] = [c[j], c[i]];
      return c;
    });
  const addSym = async (i, e) => {
    e.preventDefault();
    const sym = lists[i].add.trim().toUpperCase();
    if (!sym) return;
    if (lists[i].symbols.includes(sym)) return set(i, { err: `${sym} is already here`, add: "" });
    set(i, { busy: true, err: "" });
    try {
      await api(`/api/market/quote?symbol=${encodeURIComponent(sym)}`); // make sure Yahoo knows it
      setLists((xs) => xs.map((l, j) => (j === i ? { ...l, symbols: [...l.symbols, sym], add: "", busy: false } : l)));
    } catch (ex) {
      set(i, { busy: false, err: ex.message });
    }
  };
  const save = async () => {
    setSaving(true);
    setErr("");
    try {
      await api("/api/market/lists", "PUT", { lists: lists.map(({ name, symbols }) => ({ name, symbols })) });
      onSaved();
    } catch (ex) {
      setErr(ex.message);
      setSaving(false);
    }
  };

  return (
    <div className="mk-edit">
      {lists.map((l, i) => (
        <div className="mk-elist" key={i}>
          <div className="mk-ehead">
            <input
              className="input mk-name"
              value={l.name}
              autoFocus={focusLast && i === lists.length - 1}
              onFocus={(e) => focusLast && i === lists.length - 1 && e.target.select()}
              maxLength={40}
              placeholder="List name"
              onChange={(e) => set(i, { name: e.target.value })}
            />
            <button className="cz-b" disabled={i === 0} onClick={() => move(i, -1)} title="Move up">
              ↑
            </button>
            <button className="cz-b" disabled={i === lists.length - 1} onClick={() => move(i, 1)} title="Move down">
              ↓
            </button>
            <button
              className="cz-b"
              disabled={lists.length === 1}
              title="Delete list"
              onClick={() =>
                (!l.symbols.length || confirm(`Delete the list "${l.name}"?`)) &&
                setLists((xs) => xs.filter((_, j) => j !== i))
              }
            >
              ✕
            </button>
          </div>
          <div className="mk-syms">
            {l.symbols.map((s) => (
              <span className="mk-sym" key={s}>
                {s}
                <button title={`Remove ${s}`} onClick={() => set(i, { symbols: l.symbols.filter((x) => x !== s) })}>
                  ✕
                </button>
              </span>
            ))}
            {!l.symbols.length && (
              <span className="dim" style={{ fontSize: 12.5 }}>
                No tickers yet
              </span>
            )}
          </div>
          <form className="mk-add" onSubmit={(e) => addSym(i, e)}>
            <input
              className="input"
              value={l.add}
              placeholder="Add ticker, e.g. AMD, ^VIX, BTC-USD"
              disabled={l.busy}
              onChange={(e) => set(i, { add: e.target.value, err: "" })}
            />
            <button className="btn sm" disabled={l.busy || !l.add.trim()}>
              {l.busy ? "Checking…" : "Add"}
            </button>
          </form>
          {l.err && (
            <div className="no-t s" style={{ marginTop: 4 }}>
              {l.err}
            </div>
          )}
        </div>
      ))}
      <button
        className="btn sm"
        style={{ width: "100%", marginBottom: 12 }}
        disabled={lists.length >= 12}
        onClick={() =>
          setLists((xs) => [...xs, { name: `List ${xs.length + 1}`, symbols: [], add: "", err: "", busy: false }])
        }
      >
        + New list
      </button>
      {err && (
        <div className="no-t s" style={{ marginBottom: 8 }}>
          {err}
        </div>
      )}
      <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
        <button className="btn sm" onClick={onCancel} disabled={saving}>
          Cancel
        </button>
        <button className="btn sm acc" onClick={save} disabled={saving}>
          {saving ? "Saving…" : "Save lists"}
        </button>
      </div>
    </div>
  );
}

export default function Lists({ S, reload }) {
  const [cfg, setCfg] = useState(null); // { lists }
  const [editing, setEditing] = useState(false);
  const [updating, setUpdating] = useState(false);
  const [closed, setClosed] = useState({});

  const loadCfg = () =>
    api("/api/market/lists")
      .then(setCfg)
      .catch(() => {});
  useEffect(() => {
    loadCfg();
    try {
      setClosed(JSON.parse(localStorage.getItem("mk-closed") || "{}"));
    } catch {}
  }, []);
  const toggle = (name) =>
    setClosed((c) => {
      const n = { ...c, [name]: !c[name] };
      try {
        localStorage.setItem("mk-closed", JSON.stringify(n));
      } catch {}
      return n;
    });

  // Snapshot from before lists existed: show the old two groups
  const groups = S.market_lists || [
    { name: "Indices & macro", quotes: S.market || [], missing: [] },
    { name: "Watchlist", quotes: S.watchlist || [], missing: [] },
  ];
  const first = groups.flatMap((g) => g.quotes)[0];

  const saved = () => {
    setEditing(false);
    setUpdating(true);
    loadCfg();
    // the server re-fetches quotes in the background; pick them up when they land
    setTimeout(reload, 3000);
    setTimeout(() => {
      reload();
      setUpdating(false);
    }, 8000);
  };

  return (
    <section className="card">
      <h2>
        <span className="ic">↗</span>Markets
        <span className="r">
          {updating ? "updating quotes…" : first?.asof ? "as of " + fmtDate(first.asof + "T12:00") : ""}
          {!editing && (
            <button className="btn sm" onClick={() => cfg && setEditing("new")} disabled={!cfg} title="New list">
              + List
            </button>
          )}
          {!editing && (
            <button className="btn sm" onClick={() => cfg && setEditing(true)} disabled={!cfg}>
              Edit
            </button>
          )}
        </span>
      </h2>
      {editing ? (
        <Editor
          initial={
            editing === "new" ? [...cfg.lists, { name: `List ${cfg.lists.length + 1}`, symbols: [] }] : cfg.lists
          }
          focusLast={editing === "new"}
          onCancel={() => setEditing(false)}
          onSaved={saved}
        />
      ) : (
        <>
          {groups.map((g) => (
            <div key={g.name}>
              <button className="mk-sec" onClick={() => toggle(g.name)} aria-expanded={!closed[g.name]}>
                <span className={`caret ${closed[g.name] ? "" : "open"}`}>›</span>
                {g.name}
                <span className="n">{g.quotes.length}</span>
              </button>
              {!closed[g.name] && (
                <div className="mk">
                  {g.quotes.map((q) => (
                    <Row key={q.symbol} q={q} />
                  ))}
                  {!g.quotes.length && !g.missing?.length && (
                    <div className="empty">Empty list. Click Edit to add tickers.</div>
                  )}
                </div>
              )}
            </div>
          ))}
        </>
      )}
    </section>
  );
}
