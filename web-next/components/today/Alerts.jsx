"use client";
// Alerts card: mute toggles per alert kind, ▶ run a routine now, Test alert, and recent history. Data: /api/alerts.
import { useEffect, useState } from "react";
import { api } from "../shared/api";

const NAMES = {
  due: "Deadlines",
  market: "Watchlist",
  calendar: "Events",
  routine: "Routines",
  breaking: "Breaking",
  stocks: "Your stocks",
  ideas: "Ideas",
  risk: "Portfolio",
  custom: "Yours",
  agent: "Agent notes",
  decision: "Decisions",
};
const LABEL = { ...NAMES, test: "Test" };

function ago(at) {
  const m = Math.round((Date.now() - new Date(at)) / 6e4);
  if (!(m >= 0)) return "";
  return m < 60 ? `${Math.max(1, m)}m` : m < 1440 ? `${Math.round(m / 60)}h` : `${Math.round(m / 1440)}d`;
}
// drop the "[Fri Dec 4 2026, 9:35 AM]" stamp the phone/toast copy carries; the row already has the time
const body = (msg) => (msg || "").replace(/\n?\[[^\]]+\]\s*$/, "").trim();

// Alerts and reminders you set (usually by asking Hermes: "tell me if NVDA drops 5%"). Data: /api/alerts/custom.
function Mine() {
  const [d, setD] = useState(null);
  const load = () =>
    api("/api/alerts/custom")
      .then(setD)
      .catch(() => {});
  useEffect(() => {
    load();
    const t = setInterval(load, 60000);
    return () => clearInterval(t);
  }, []);
  const del = async (id) => {
    await api(`/api/alerts/custom/${id}`, "DELETE").catch(() => {});
    load();
  };
  const rows = d?.items || [];
  return (
    <div className="al-mine">
      <div className="al-mh">
        Your alerts <span className="dim">ask Hermes: "tell me if NVDA drops 5%"</span>
      </div>
      {!rows.length && <div className="empty">None set.</div>}
      {rows.slice(0, 12).map((x) => (
        <div key={x.id} className={`al-my ${x.fired ? "fired" : ""}`}>
          <span>{d.text[x.id]}</span>
          <span className="dim">{x.fired ? `fired ${ago(x.fired)} ago` : "waiting"}</span>
          <button className="link" onClick={() => del(x.id)} aria-label="Delete alert">
            ✕
          </button>
        </div>
      ))}
    </div>
  );
}

export default function Alerts() {
  const [a, setA] = useState(null);
  const [sent, setSent] = useState(""); // "" | "sending" | "sent" | error text
  const [openRow, setOpenRow] = useState(null);
  const [all, setAll] = useState(false);
  const [kinds, setKinds] = useState(false); // phone: alert-type toggles folded away
  const load = () =>
    api("/api/alerts")
      .then(setA)
      .catch(() => {});
  useEffect(() => {
    load();
    const t = setInterval(load, 60000);
    return () => clearInterval(t);
  }, []);

  // flip it right away, then save; put it back if the save fails
  const mute = async (kind) => {
    const muted = !a.muted[kind];
    setA((x) => ({ ...x, muted: { ...x.muted, [kind]: muted } }));
    try {
      await api("/api/alerts/mute", "POST", { kind, muted });
    } catch {
      setA((x) => ({ ...x, muted: { ...x.muted, [kind]: !muted } }));
    }
  };
  const test = async () => {
    setSent("sending");
    try {
      const r = await api("/api/alerts/test", "POST");
      setSent(r.errors?.length ? r.errors.join(", ") : "sent");
    } catch (e) {
      setSent(String(e.message || e));
    }
    load();
    setTimeout(() => setSent(""), 4000);
  };

  if (!a)
    return (
      <section className="card al">
        <h2>
          <span className="ic">!</span>Alerts
        </h2>
      </section>
    );
  const recent = a.history.slice(0, all ? 30 : 5);
  return (
    <section className="card al">
      <h2>
        <span className="ic">!</span>Alerts
        <span className="r">
          {sent && sent !== "sending" && (
            <span className={sent === "sent" ? "dim" : "down"} title={sent}>
              {sent === "sent" ? "Sent ✓" : "Failed"}
            </span>
          )}
          <button
            className="btn sm"
            disabled={sent === "sending"}
            onClick={test}
            title="Send a test toast (and phone alert, if set up)"
          >
            {sent === "sending" ? "…" : "Test"}
          </button>
        </span>
      </h2>
      <div className="al-body">
        <button className="btn sm al-kbtn" onClick={() => setKinds(!kinds)} aria-expanded={kinds}>
          Alert types {Object.keys(NAMES).filter((k) => !a.muted[k]).length}/{Object.keys(NAMES).length} on{" "}
          {kinds ? "▴" : "▾"}
        </button>
        <div className={`al-sw ${kinds ? "open" : ""}`}>
          {Object.keys(NAMES).map((k) => (
            <button
              key={k}
              className={`al-t ${a.muted[k] ? "" : "on"}`}
              onClick={() => mute(k)}
              aria-pressed={!a.muted[k]}
              title={a.muted[k] ? `${NAMES[k]} alerts are off` : `${NAMES[k]} alerts are on`}
            >
              <span className="al-dot" />
              {NAMES[k]}
            </button>
          ))}
        </div>
        <div className="al-list">
          {!recent.length && <div className="empty">Nothing yet.</div>}
          {recent.map((h, i) => {
            const id = h.key + h.at;
            const isOpen = openRow === id;
            return (
              <div className={`al-row ${isOpen ? "open" : ""}`} key={id + i}>
                <button className="al-rb" onClick={() => setOpenRow(isOpen ? null : id)} aria-expanded={isOpen}>
                  <span className="al-k">{LABEL[h.kind] || h.kind}</span>
                  <span className="al-ti">
                    {h.title}
                    {!!h.errors?.length && (
                      <span className="down" title={h.errors.join(", ")}>
                        {" "}
                        ⚠
                      </span>
                    )}
                  </span>
                  <span className="al-at" title={new Date(h.at).toLocaleString()}>
                    {ago(h.at)}
                  </span>
                </button>
                {isOpen && <div className="al-msg">{body(h.message)}</div>}
              </div>
            );
          })}
          {a.history.length > 5 && (
            <button
              className="link al-more"
              onClick={() => {
                setAll(!all);
                setOpenRow(null);
              }}
            >
              {all ? "Less" : `All ${Math.min(30, a.history.length)}`}
            </button>
          )}
          {a.error && <div className="no-t s">{a.error}</div>}
        </div>
        <Mine />
      </div>
    </section>
  );
}
