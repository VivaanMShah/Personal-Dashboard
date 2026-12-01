"use client";
import { useEffect, useRef, useState } from "react";
import { api, stream } from "./api";

const newSession = () => Math.random().toString(36).slice(2, 10);

export default function Jarvis() {
  const [session, setSession] = useState("");
  const [items, setItems] = useState([]); // {kind:'u'|'a'|'tool'|'err'|'note', ...}
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState(null);
  const [profile, setProfile] = useState("assistant");
  const threadRef = useRef(null);
  const abortRef = useRef(null);

  useEffect(() => {
    let sid = "";
    try { sid = localStorage.getItem("jarvis-session") || ""; } catch {}
    if (!sid) sid = newSession();
    try { localStorage.setItem("jarvis-session", sid); } catch {}
    setSession(sid);
    try { setProfile(localStorage.getItem("jarvis-profile") || "assistant"); } catch {}
    api("/api/jarvis/status").then(setStatus).catch(() => setStatus({ model_ok: false }));
  }, []);

  useEffect(() => {
    threadRef.current?.scrollTo(0, 1e9);
  }, [items]);

  const push = (it) => setItems((xs) => [...xs, it]);
  const upsertTool = (ev) =>
    setItems((xs) => {
      const i = xs.findIndex((x) => x.kind === "tool" && x.id === ev.id);
      if (i < 0) return [...xs, { kind: "tool", ...ev }];
      const copy = xs.slice();
      copy[i] = { ...copy[i], ...ev };
      return copy;
    });
  const appendText = (delta) =>
    setItems((xs) => {
      const last = xs[xs.length - 1];
      if (last?.kind === "a" && last.live) return [...xs.slice(0, -1), { ...last, text: last.text + delta }];
      return [...xs, { kind: "a", text: delta, live: true }];
    });
  const endText = () => setItems((xs) => xs.map((x) => (x.live ? { ...x, live: false } : x)));

  const send = async (msg) => {
    msg = (msg ?? text).trim();
    if (!msg || busy) return;
    setText("");
    push({ kind: "u", text: msg });
    setBusy(true);
    abortRef.current = new AbortController();
    try {
      await stream("/api/jarvis/chat", { session, message: msg, profile }, (ev) => {
        if (ev.type === "text") appendText(ev.delta);
        else if (ev.type === "tool") { endText(); upsertTool(ev); }
        else if (ev.type === "done") endText();
        else if (ev.type === "denied") { endText(); push({ kind: "note", text: `Stopped: you denied ${ev.tool}.` }); }
        else if (ev.type === "stopped") { endText(); push({ kind: "note", text: "Stopped." }); }
        else if (ev.type === "limit") { endText(); push({ kind: "note", text: `Hit the ${ev.steps}-step limit.` }); }
        else if (ev.type === "error") { endText(); push({ kind: "err", text: ev.message }); }
      }, abortRef.current.signal);
    } catch (e) {
      if (e.name !== "AbortError") push({ kind: "err", text: e.message });
    }
    endText();
    setBusy(false);
  };

  const decide = (id, decision) =>
    api("/api/jarvis/approve", "POST", { session, call_id: id, decision }).catch((e) => push({ kind: "err", text: e.message }));
  const stop = () => api("/api/jarvis/stop", "POST", { session });
  const reset = async () => {
    await api("/api/jarvis/reset", "POST", { session }).catch(() => {});
    const sid = newSession();
    try { localStorage.setItem("jarvis-session", sid); } catch {}
    setSession(sid);
    setItems([]);
  };

  const modelDot = busy ? "busy" : status?.model_ok ? "ok" : "bad";

  return (
    <section className="card jv">
      <div className="jv-head">
        <span className={`dot ${modelDot}`} />
        <b>Jarvis</b>
        <span className="dim">
          {busy ? "working…" : status?.model_ok ? `local model · ${status.models?.[0] || "ready"}` : status ? "local model offline" : "…"}
        </span>
        <span className="sp" />
        <div className="seg" title="Fewer tools = fewer tokens and better choices from the local model">
          {[["chat", "Chat"], ["assistant", "Assistant"], ["operator", "Operator"]].map(([k, l]) => (
            <button key={k} className={profile === k ? "on" : ""} disabled={busy}
              onClick={() => { setProfile(k); try { localStorage.setItem("jarvis-profile", k); } catch {} }}>{l}</button>
          ))}
        </div>
        {busy && <button className="btn sm hot" onClick={stop}>■ Stop</button>}
        <button className="btn sm" onClick={reset}>New chat</button>
      </div>

      <div className="thread" ref={threadRef}>
        {!items.length && (
          <div className="dim" style={{ margin: "auto", textAlign: "center", maxWidth: 420 }}>
            {status && !status.model_ok ? (
              <>Jarvis runs on your local model, and it isn't reachable{status.strata_url ? ` at ${status.strata_url}` : ""}.<br />
                Start llama-server with <span className="mono">--jinja</span> and set <span className="mono">[strata] url</span> in config.toml.</>
            ) : (
              <>{{ chat: "Chat mode: no tools, just talk.",
                   assistant: "Ask me to do things on your PC. Anything risky shows up here for you to approve first.",
                   operator: "Operator mode: I can see the screen and click, type and open apps. Every action asks you first." }[profile]}</>
            )}
          </div>
        )}
        {items.map((it, i) => {
          if (it.kind === "u") return <div key={i} className="msg u">{it.text}</div>;
          if (it.kind === "a") return <div key={i} className="msg a">{it.text}</div>;
          if (it.kind === "err") return <div key={i} className="msg err">{it.text}</div>;
          if (it.kind === "note") return <div key={i} className="dim" style={{ alignSelf: "center" }}>{it.text}</div>;
          return <ToolCard key={it.id} t={it} decide={decide} />;
        })}
      </div>

      <form className="compose" onSubmit={(e) => { e.preventDefault(); send(); }}>
        <textarea className="input" rows={1} value={text} placeholder="Tell Jarvis what to do…"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
        <button className="btn acc" disabled={busy}>Send</button>
      </form>
      <div className="chips">
        {["What's due this week?", "List my Downloads folder", "Open Spotify", "How much disk space is free?"].map((q) => (
          <button key={q} onClick={() => send(q)}>{q}</button>
        ))}
      </div>
    </section>
  );
}

function ToolCard({ t, decide }) {
  const args = JSON.stringify(t.args, null, 1);
  return (
    <div className={`tc ${t.status === "pending" ? "pending" : ""}`}>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <span className="name">{t.tool}</span>
        <span className={`tier ${t.tier}`}>{t.tier}</span>
        <span className="dim">{{ pending: "waiting for you", running: "running…", ok: "done", error: "failed", denied: "denied", blocked: "blocked" }[t.status]}</span>
      </div>
      {t.tool === "escalate_to_claude" ? (
        <><div className="dim" style={{ marginTop: 6 }}>Prompt that will be sent to Claude:</div><pre>{t.args?.prompt}</pre></>
      ) : args !== "{}" && <pre>{args}</pre>}
      {t.reason && <div className="warn">{t.reason}</div>}
      {t.tainted && t.status === "pending" && <div className="warn">⚠ Triggered after reading external content</div>}
      {t.status === "pending" && (
        <div className="acts">
          <button className="btn sm acc" onClick={() => decide(t.id, "approve")}>Approve</button>
          <button className="btn sm hot" onClick={() => decide(t.id, "deny")}>Deny</button>
          {t.tool !== "escalate_to_claude" && !t.tainted && (
            <button className="btn sm" onClick={() => decide(t.id, "approve_all")}>Approve all {t.tool} this session</button>
          )}
        </div>
      )}
      {t.result && <details><summary className="dim" style={{ cursor: "pointer", marginTop: 6 }}>result</summary><pre>{t.result}</pre></details>}
    </div>
  );
}
