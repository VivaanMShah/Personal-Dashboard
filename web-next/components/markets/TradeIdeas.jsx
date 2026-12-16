"use client";
// Trade ideas tracked on paper (never real orders): yours and Hermes', with a scorecard of how they did.
// Data: /api/invest/ideas (agent/invest/ideas.py). "Ask Hermes" queues an ideas job; its ideas arrive via add_trade_idea.
import { useEffect, useState } from "react";
import { api } from "../shared/api";
import { startJob } from "../shared/api";

const pct = (v) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`);
const EMPTY = {
  symbol: "",
  direction: "long",
  thesis: "",
  entry: "",
  entry_rule: "above",
  stop: "",
  target: "",
  review: "",
};

export default function TradeIdeas() {
  const [d, setD] = useState(null);
  const [form, setForm] = useState(null);
  const [err, setErr] = useState("");
  const [asked, setAsked] = useState("");
  const [show, setShow] = useState("active"); // active | closed
  const load = () =>
    api("/api/invest/ideas")
      .then(setD)
      .catch(() => {});
  useEffect(() => {
    load();
    const t = setInterval(load, 60000);
    return () => clearInterval(t);
  }, []);

  const save = async (e) => {
    e.preventDefault();
    setErr("");
    const num = (v) => (v === "" ? null : Number(v));
    try {
      await api("/api/invest/ideas", "POST", {
        ...form,
        entry: num(form.entry),
        stop: num(form.stop),
        target: num(form.target),
        entry_rule: form.entry === "" ? null : form.entry_rule,
        review: form.review || null,
      });
      setForm(null);
      load();
    } catch (x) {
      setErr(x.message);
    }
  };
  const close = async (i) => {
    await api(`/api/invest/ideas/${i.id}`, "PATCH", { status: "closed" }).catch(() => {});
    load();
  };
  const del = async (i) => {
    if (confirm(`Delete idea #${i.id} (${i.symbol})?`)) {
      await api(`/api/invest/ideas/${i.id}`, "DELETE").catch(() => {});
      load();
    }
  };
  const ask = async () => {
    try {
      await startJob("ideas");
      setAsked("Asked Hermes. New ideas show up here in a few minutes.");
    } catch (x) {
      setAsked(x.message);
    }
  };

  const sc = d?.scorecard;
  const rows = (d?.ideas || []).filter((i) => (show === "active") === ["watching", "open"].includes(i.status));
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  return (
    <section className="card dk ti">
      <h2>
        <span className="ic">✎</span>Trade ideas
        <span className="r">
          <div className="seg">
            <button className={show === "active" ? "on" : ""} onClick={() => setShow("active")}>
              Active
            </button>
            <button className={show === "closed" ? "on" : ""} onClick={() => setShow("closed")}>
              Closed
            </button>
          </div>
          <button className="btn sm" onClick={() => setForm(form ? null : EMPTY)}>
            {form ? "Cancel" : "+ Idea"}
          </button>
          <button className="btn sm acc" onClick={ask} title="Hermes reads the desk and suggests 1-3 ideas to track">
            Ask Hermes
          </button>
        </span>
      </h2>
      {sc && (
        <div className="ti-sc">
          <span>
            <b>{sc.win_rate == null ? "—" : `${sc.win_rate}%`}</b> win rate
          </span>
          <span>
            <b className={sc.avg_return > 0 ? "up" : sc.avg_return < 0 ? "down" : ""}>{pct(sc.avg_return)}</b> avg
            closed ({sc.closed})
          </span>
          <span>
            <b className={sc.open_avg > 0 ? "up" : sc.open_avg < 0 ? "down" : ""}>{pct(sc.open_avg)}</b> open ({sc.open}
            )
          </span>
          <span>
            <b>{sc.watching}</b> waiting
          </span>
          {Object.entries(sc.by_source || {}).map(([s, v]) => (
            <span key={s} className="dim">
              {s}: {pct(v.avg_return)} over {v.closed}
            </span>
          ))}
        </div>
      )}
      {asked && <div className="dim s">{asked}</div>}
      {form && (
        <form className="ti-form" onSubmit={save}>
          <input placeholder="Symbol" value={form.symbol} onChange={set("symbol")} maxLength={10} required />
          <select value={form.direction} onChange={set("direction")}>
            <option value="long">Long</option>
            <option value="short">Short</option>
          </select>
          <input
            placeholder="Entry (blank = now)"
            type="number"
            step="any"
            value={form.entry}
            onChange={set("entry")}
          />
          {form.entry !== "" && (
            <select value={form.entry_rule} onChange={set("entry_rule")}>
              <option value="above">when above</option>
              <option value="below">when below</option>
            </select>
          )}
          <input placeholder="Stop" type="number" step="any" value={form.stop} onChange={set("stop")} />
          <input placeholder="Target" type="number" step="any" value={form.target} onChange={set("target")} />
          <input type="date" title="Review date" value={form.review} onChange={set("review")} />
          <textarea
            placeholder="Thesis: why, and what would prove it wrong"
            value={form.thesis}
            onChange={set("thesis")}
            required
            rows={2}
          />
          <button className="btn sm acc">Track it</button>
          {err && <span className="down s">{err}</span>}
        </form>
      )}
      <div className="dk-list">
        {!rows.length && (
          <div className="empty">{show === "active" ? "No ideas being tracked." : "Nothing closed yet."}</div>
        )}
        {rows.map((i) => (
          <div className="ti-row" key={i.id} title={i.thesis}>
            <span className="dk-tk">
              <b>{i.symbol}</b>
            </span>
            <span className="ti-m">
              <span className={`chip ${i.direction === "short" ? "down" : "up"}`}>{i.direction}</span>{" "}
              <span className="chip">{i.status}</span> <span className="dim">{i.source}</span>
              <span className="ti-th">{i.thesis}</span>
              <span className="dim s">
                {i.start_price ? `from $${i.start_price}` : i.entry ? `entry ${i.entry_rule} $${i.entry}` : ""}
                {i.stop ? ` · stop $${i.stop}` : ""}
                {i.target ? ` · target $${i.target}` : ""}
                {i.review ? ` · review ${i.review}` : ""}
                {i.links?.map((u, k) => (
                  <a key={k} href={u} target="_blank" rel="noreferrer">
                    {" "}
                    · source
                  </a>
                ))}
              </span>
            </span>
            <span className={`ti-r ${i.return_pct > 0 ? "up" : i.return_pct < 0 ? "down" : ""}`}>
              {pct(i.return_pct)}
            </span>
            <span className="ti-a">
              {["watching", "open"].includes(i.status) && (
                <button className="link" onClick={() => close(i)} title="Close on paper at today's price">
                  close
                </button>
              )}
              <button className="link" onClick={() => del(i)}>
                ✕
              </button>
            </span>
          </div>
        ))}
      </div>
      <div className="dim s ti-note">
        Paper tracking only. Nothing here places orders, and none of it is financial advice.
      </div>
    </section>
  );
}
