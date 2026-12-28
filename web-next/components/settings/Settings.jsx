"use client";
// Settings page (#settings): connect your accounts and change what the dashboard does. Fields come from agent/config.py.
// Saved secrets are never sent to the page, so a secret box is always empty and only says whether one is set.
import { useCallback, useEffect, useState } from "react";
import { api } from "../shared/api";

const id = (f) => `${f.section}.${f.key}`;
const shown = (f) => (f.kind === "list" ? (f.value || []).join(", ") : (f.value ?? ""));
const OPT = { "": "Off", discord: "Discord", telegram: "Telegram", act: "Act", suggest: "Suggest" };

function Field({ f, draft, onChange }) {
  const edited = draft !== undefined;
  const v = edited ? draft : shown(f);
  const [see, setSee] = useState(false);
  const hid = `st-${id(f)}`;
  let input;
  if (f.kind === "bool") {
    input = (
      <button
        type="button"
        id={hid}
        role="switch"
        aria-checked={!!v}
        aria-label={f.label}
        className={`st-sw ${v ? "on" : ""}`}
        onClick={() => onChange(!v)}
      >
        <i />
      </button>
    );
  } else if (f.kind === "choice") {
    input = (
      <div className="seg" role="group" aria-label={f.label}>
        {f.options.map((o) => (
          <button type="button" key={o} className={String(v) === o ? "on" : ""} onClick={() => onChange(o)}>
            {OPT[o] || o}
          </button>
        ))}
      </div>
    );
  } else if (f.kind === "secret") {
    input = (
      <div className="st-secret">
        <input
          id={hid}
          className="input"
          type={see ? "text" : "password"}
          autoComplete="new-password"
          spellCheck={false}
          value={edited ? draft || "" : ""}
          placeholder={
            draft === null
              ? "Will be removed when you save"
              : f.set
                ? "Saved. Paste a new one to replace it"
                : "Not set"
          }
          onChange={(e) => onChange(e.target.value || undefined)}
        />
        {edited && draft && (
          <button type="button" className="btn sm" onClick={() => setSee(!see)}>
            {see ? "Hide" : "Show"}
          </button>
        )}
        {f.set && !draft && (
          <button type="button" className="btn sm" onClick={() => onChange(draft === null ? undefined : null)}>
            {draft === null ? "Keep" : "Remove"}
          </button>
        )}
      </div>
    );
  } else {
    input = (
      <input
        id={hid}
        className="input"
        type={f.kind === "number" ? "number" : "text"}
        step="any"
        value={v}
        spellCheck={false}
        onChange={(e) => onChange(e.target.value)}
      />
    );
  }
  return (
    <div className={`st-field ${f.kind === "bool" ? "row" : ""}`}>
      <label htmlFor={hid}>
        {f.label}
        {f.kind === "secret" && f.set && <span className="st-ok">set</span>}
      </label>
      {input}
      {f.hint && <div className="st-hint">{f.hint}</div>}
    </div>
  );
}

function Google({ setup, reload }) {
  const [msg, setMsg] = useState("");
  const waiting = setup?.google_auth === "waiting";
  useEffect(() => {
    if (!waiting) return;
    const t = setInterval(reload, 3000);
    return () => clearInterval(t);
  }, [waiting, reload]);
  const upload = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    try {
      await api("/api/connect/google/credentials", "POST", JSON.parse(await file.text()));
      setMsg("File saved. Now sign in.");
      reload();
    } catch (x) {
      setMsg(x instanceof SyntaxError ? "That isn't a JSON file" : x.message);
    }
  };
  const signIn = async () => {
    try {
      await api("/api/connect/google", "POST");
      setMsg("");
      setTimeout(reload, 500);
    } catch (x) {
      setMsg(x.message);
    }
  };
  const failed = String(setup?.google_auth || "").startsWith("error");
  return (
    <div className="st-google">
      <label className="btn sm">
        {setup?.google_creds ? "Replace client file" : "Add client file"}
        <input type="file" accept=".json,application/json" onChange={upload} hidden />
      </label>
      <button className="btn sm" onClick={signIn} disabled={!setup?.google_creds || waiting}>
        {waiting ? "Waiting for sign-in…" : setup?.google ? "Sign in again" : "Sign in"}
      </button>
      <div className="st-hint">
        {msg ||
          (failed
            ? "Google sign-in didn't finish. Try again."
            : "The client file is the JSON from Google Cloud (steps in docs/DETAILS.md). Sign-in opens a browser on the PC, so do it there.")}
      </div>
    </div>
  );
}

// Settings > Portfolio > Robinhood: sign in on Robinhood's page, then positions and cash sync on their own (read only).
function Robinhood() {
  const [s, setS] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const load = useCallback(
    () =>
      api("/api/connect/robinhood")
        .then(setS)
        .catch(() => {}),
    [],
  );
  useEffect(() => {
    load();
  }, [load]);
  useEffect(() => {
    if (!s?.waiting) return;
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [s?.waiting, load]);
  const go = async (path, method) => {
    setBusy(true);
    setMsg("");
    try {
      setS(await api(`/api/connect/robinhood${path}`, method));
    } catch (e) {
      setMsg(e.message);
      load();
    }
    setBusy(false);
  };
  const live = s?.connected && !s.expired;
  const when = s?.synced_at
    ? new Date(s.synced_at).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })
    : "";
  const error = msg || s?.error;
  return (
    <div className="st-field">
      <div className="st-head">
        <b>Robinhood</b>
        {s && (
          <span className={`st-state ${live ? "on" : s.expired ? "st-bad" : ""}`}>
            {live ? "Connected" : s.expired ? "Sign-in expired" : "Not connected"}
          </span>
        )}
      </div>
      <div className="st-google">
        {live ? (
          <button type="button" className="btn sm" disabled={busy} onClick={() => go("/sync", "POST")}>
            {busy ? "Working…" : "Sync now"}
          </button>
        ) : (
          <button type="button" className="btn sm" disabled={!s || busy} onClick={() => go("", "POST")}>
            {s?.waiting ? "Open sign-in again" : s?.expired ? "Reconnect Robinhood" : "Connect Robinhood"}
          </button>
        )}
        {s?.connected && (
          <button type="button" className="btn sm" disabled={busy} onClick={() => go("", "DELETE")}>
            Disconnect
          </button>
        )}
      </div>
      {error && (
        <div className="st-bad" role="status">
          {error}
        </div>
      )}
      <div className="st-hint">
        {s?.waiting
          ? "Waiting for you to sign in, in the browser on the PC."
          : live
            ? `${when ? `${s.account}, ${s.positions} positions, synced ${when}. ` : ""}Syncs every 30 minutes and replaces hand edits and CSV uploads.`
            : "Opens Robinhood's own sign-in on the PC, so do it there. The dashboard only reads positions and cash, but Robinhood's access isn't read-only: it could also trade in a separate Agentic account. Leave that account empty."}
      </div>
    </div>
  );
}

// Settings > Portfolio: upload a broker CSV, see what it found, then replace your positions with it.
function Portfolio() {
  const [file, setFile] = useState(null);
  const [found, setFound] = useState(null);
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  const send = async (text, save) => {
    setBusy(true);
    try {
      const r = await api("/api/holdings/import", "POST", { csv: text, save });
      setFound(r);
      setMsg(
        save
          ? { ok: true, message: `Saved ${r.positions.length} positions. The Portfolio card shows them now.` }
          : null,
      );
    } catch (e) {
      setFound(null);
      setMsg({ ok: false, message: e.message });
    }
    setBusy(false);
  };
  const pick = async (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    const text = await f.text();
    setFile({ name: f.name, text });
    send(text, false);
  };
  return (
    <div className="card st-card">
      <div className="st-head">
        <h2>Portfolio</h2>
      </div>
      <div className="st-hint">
        Your positions, priced live on the Markets tab. Nothing here can trade. You can also edit them by hand on the
        Portfolio card.
      </div>
      <Robinhood />
      <div className="st-field">
        <label className="btn sm">
          {file ? "Choose another file" : "Upload a CSV"}
          <input type="file" accept=".csv,text/csv" hidden onChange={pick} />
        </label>
        <div className="st-hint">
          Robinhood: Account &gt; Reports and statements &gt; Reports, download the activity CSV (all time). Other
          brokers: export your positions as CSV.
        </div>
      </div>
      {found && (
        <div className="st-field">
          <div className="st-hint">
            {file?.name}: {found.kind}, {found.positions.length} open position{found.positions.length === 1 ? "" : "s"}
          </div>
          <div className="st-hint">
            {found.positions
              .slice(0, 12)
              .map(
                (p) => `${p.symbol} ${+p.shares.toFixed(4)}${p.avg_cost != null ? ` @ ${p.avg_cost.toFixed(2)}` : ""}`,
              )
              .join(" · ")}
            {found.positions.length > 12 ? " …" : ""}
          </div>
        </div>
      )}
      <div className="st-foot">
        <button
          type="button"
          className="btn acc"
          disabled={!found || found.saved || busy}
          onClick={() => send(file.text, true)}
        >
          {busy ? "Working…" : "Replace my positions"}
        </button>
        {msg && (
          <span className={msg.ok ? "st-good" : "st-bad"} role="status">
            {msg.message}
          </span>
        )}
      </div>
    </div>
  );
}

const TESTS = ["ical", "notion", "google", "models"];

export default function Settings({ onCustomize }) {
  const [groups, setGroups] = useState(null);
  const [setup, setSetup] = useState(null);
  const [draft, setDraft] = useState({});
  const [note, setNote] = useState({});
  const [busy, setBusy] = useState("");

  const reload = useCallback(
    () =>
      api("/api/setup")
        .then(setSetup)
        .catch(() => {}),
    [],
  );
  const load = useCallback(
    () =>
      api("/api/settings")
        .then((r) => setGroups(r.groups))
        .catch((e) => setNote({ all: { ok: false, message: e.message } })),
    [],
  );
  useEffect(() => {
    load();
    reload();
  }, [load, reload]);

  const dirty = (g) => g.fields.filter((f) => draft[id(f)] !== undefined);
  const set = (f, v) =>
    setDraft((d) => {
      const n = { ...d, [id(f)]: v };
      if (v === undefined || (f.kind !== "secret" && String(v) === String(shown(f)))) delete n[id(f)];
      return n;
    });
  const unsaved = Object.keys(draft).length > 0;
  useEffect(() => {
    if (!unsaved) return;
    const warn = (e) => e.preventDefault();
    addEventListener("beforeunload", warn);
    return () => removeEventListener("beforeunload", warn);
  }, [unsaved]);

  const test = async (g) => {
    setBusy(g.id);
    try {
      const r = await api(`/api/settings/test/${g.id}`, "POST");
      setNote((n) => ({ ...n, [g.id]: r }));
    } catch (e) {
      setNote((n) => ({ ...n, [g.id]: { ok: false, message: e.message } }));
    }
    setBusy("");
  };
  const save = async (g) => {
    const ch = dirty(g);
    setBusy(g.id);
    try {
      const r = await api("/api/settings", "POST", {
        changes: ch.map((f) => ({ section: f.section, key: f.key, value: draft[id(f)] ?? "" })),
      });
      setGroups(r.groups);
      setDraft((d) => Object.fromEntries(Object.entries(d).filter(([k]) => !ch.some((f) => id(f) === k))));
      setNote((n) => ({ ...n, [g.id]: { ok: true, message: "Saved" } }));
      reload();
      if (
        g.id === "models" ||
        (["ical", "notion"].includes(g.id) && ch.some((f) => f.kind === "secret" && draft[id(f)]))
      )
        await test(g);
    } catch (e) {
      const f = g.fields.find((x) => e.message.startsWith(x.key + ": "));
      setNote((n) => ({
        ...n,
        [g.id]: { ok: false, message: f ? `${f.label}: ${e.message.slice(f.key.length + 2)}` : e.message },
      }));
    }
    setBusy("");
  };

  if (!groups)
    return (
      <div className="st-page">
        <div className="card">{note.all ? note.all.message : "Loading…"}</div>
      </div>
    );
  const on = {
    ical: setup?.ical,
    notion: setup?.notion,
    google: setup?.google,
    models: setup?.model || setup?.cloud,
  };
  const label = { models: setup?.model ? "Local model up" : setup?.cloud ? "Using cloud model" : "No model on" };
  return (
    <div className="st-page">
      <div className="st-top">
        <div>
          <h1>Settings</h1>
          <div className="st-hint">
            Saved only on your PC. Keys and private links go in .env, the rest in config.toml. Git ignores both.
          </div>
        </div>
        <button className="btn sm" onClick={onCustomize}>
          Look and layout
        </button>
      </div>
      <div className="st-grid">
        {groups.map((g) => {
          const n = dirty(g).length,
            msg = note[g.id];
          return (
            <form
              className="card st-card"
              key={g.id}
              onSubmit={(e) => {
                e.preventDefault();
                if (n) save(g);
              }}
            >
              <div className="st-head">
                <h2>{g.title}</h2>
                {g.id in on &&
                  setup &&
                  (g.id === "google" && setup.google_expired ? (
                    <span className="st-state st-bad">Sign-in expired</span>
                  ) : (
                    <span className={`st-state ${on[g.id] ? "on" : ""}`}>
                      {label[g.id] || (on[g.id] ? "Connected" : "Not connected")}
                    </span>
                  ))}
              </div>
              <div className="st-hint">{g.blurb}</div>
              {g.id === "google" && <Google setup={setup} reload={reload} />}
              {g.fields.map((f) => (
                <Field key={id(f)} f={f} draft={draft[id(f)]} onChange={(v) => set(f, v)} />
              ))}
              <div className="st-foot">
                <button type="submit" className="btn acc" disabled={!n || !!busy}>
                  {busy === g.id ? "Working…" : "Save"}
                </button>
                {TESTS.includes(g.id) && (
                  <button
                    type="button"
                    className="btn"
                    disabled={!!busy || n > 0 || (g.id !== "models" && !on[g.id])}
                    onClick={() => test(g)}
                  >
                    Test
                  </button>
                )}
                {msg && !n && (
                  <span className={msg.ok ? "st-good" : "st-bad"} role="status">
                    {msg.message}
                  </span>
                )}
                {n > 0 &&
                  (msg && !msg.ok ? (
                    <span className="st-bad" role="status">
                      {msg.message}
                    </span>
                  ) : (
                    <span className="st-hint">Not saved yet</span>
                  ))}
              </div>
            </form>
          );
        })}
        <Portfolio />
      </div>
    </div>
  );
}
