"use client";
// Header power button: turn the local model and the Hermes bots on or off, from this PC or any device on Tailscale.
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";

const WORD = { on: "On", off: "Off", starting: "Starting…", crashed: "Crashed" };
const BOT = { discord: "Discord", "admin:discord": "Admin", telegram: "Telegram" };

function Row({ title, sub, s, busy, onFlip, disabled }) {
  const on = s?.state === "on" || s?.state === "starting";
  return (
    <div className="pw-row">
      <div>
        <b>{title}</b>
        <div className="pw-sub">
          {busy ? "Working…" : WORD[s?.state] || "—"}
          {sub && !busy ? ` · ${sub}` : ""}
        </div>
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={on}
        aria-label={title}
        className={`pw-sw ${on ? "on" : ""}`}
        disabled={busy || disabled || !s}
        onClick={() => onFlip(!on)}
      >
        <i />
      </button>
    </div>
  );
}

export default function Power() {
  const [open, setOpen] = useState(false);
  const [p, setP] = useState(null);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState({});
  const box = useRef(null);

  const poll = useCallback(
    () =>
      api("/api/power")
        .then(setP)
        .catch(() => setP(null)),
    [],
  );
  useEffect(() => {
    poll();
    const t = setInterval(
      () => {
        if (!document.hidden) poll();
      },
      open ? 3000 : 20000,
    );
    return () => clearInterval(t);
  }, [open, poll]);
  useEffect(() => {
    if (!open) return;
    const out = (e) => {
      if (!box.current?.contains(e.target)) setOpen(false);
    };
    const esc = (e) => e.key === "Escape" && setOpen(false);
    addEventListener("pointerdown", out);
    addEventListener("keydown", esc);
    return () => {
      removeEventListener("pointerdown", out);
      removeEventListener("keydown", esc);
    };
  }, [open]);

  const flip = async (what, on, force = false) => {
    setBusy(what);
    setErr({});
    try {
      const r = await api("/api/power", "POST", { what, on, force });
      setP(r);
      setErr(r.errors || {});
    } catch (x) {
      setErr({ [what]: String(x.message || x) });
    }
    setBusy("");
  };
  const is = (w) => busy === w || busy === "all";
  const states = [p?.model?.state, p?.bot?.state];
  const light = !p
    ? "off"
    : states.includes("starting") || busy
      ? "mid"
      : states.every((s) => s === "on")
        ? "on"
        : states.includes("on")
          ? "mid"
          : "off";
  const bots = (p?.bot?.bots || [])
    .filter((b) => b.state === "connected")
    .map((b) => BOT[b.name] || b.name)
    .join(" + ");
  const msg = Object.values(err)[0];

  return (
    <div className="pw" ref={box}>
      <button
        className="gear"
        onClick={() => setOpen((o) => !o)}
        title="Agent on/off"
        aria-label="Agent on/off"
        aria-expanded={open}
      >
        <svg
          width="18"
          height="18"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
        >
          <path d="M12 3v9M6.5 7a8 8 0 1 0 11 0" />
        </svg>
        <i className={`pw-dot ${light}`} />
      </button>
      {open && (
        <div className="pw-pop" role="dialog" aria-label="Agent on/off">
          <Row
            title="Local model"
            sub={p?.model?.state === "starting" && p.model.percent != null ? `${Math.round(p.model.percent)}%` : ""}
            s={p?.model}
            busy={is("model")}
            disabled={p && !p.model.can_start && p.model.state === "off"}
            onFlip={(on) => flip("model", on)}
          />
          <Row title="Hermes bots" sub={bots} s={p?.bot} busy={is("bot")} onFlip={(on) => flip("bot", on)} />
          {!p && <div className="pw-err">Can't reach the dashboard server.</div>}
          {msg && (
            <div className="pw-err">
              {msg}
              {err.bot && p?.bot?.state === "on" && (
                <button className="btn sm" onClick={() => flip("bot", false, true)}>
                  Stop anyway
                </button>
              )}
            </div>
          )}
          <div className="pw-all">
            <button className="btn sm acc" disabled={!p || !!busy} onClick={() => flip("all", true)}>
              All on
            </button>
            <button className="btn sm" disabled={!p || !!busy} onClick={() => flip("all", false)}>
              All off
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
