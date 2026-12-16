"use client";
// The right-hand panel of the Chat tab: what the local model is doing (state, speed, GPU, totals). Data: /api/model/stats + /api/llm.
export const k = (n) =>
  n == null
    ? "—"
    : n >= 1e6
      ? `${(n / 1e6).toFixed(1)}M`
      : n >= 1e3
        ? `${(n / 1e3).toFixed(n >= 1e4 ? 0 : 1)}K`
        : `${n}`;
const dur = (s) =>
  s == null
    ? "—"
    : s < 3600
      ? `${Math.round(s / 60)}m`
      : s < 86400
        ? `${(s / 3600).toFixed(1)}h`
        : `${Math.round(s / 86400)}d`;
const STATE = {
  generating: "Writing",
  reading: "Reading prompt",
  loading: "Loading",
  idle: "Idle",
  asleep: "Asleep",
  unloaded: "Unloaded",
  off: "Off",
};

function Spark({ data }) {
  if (!data?.length) return <div className="mc-spark empty" />;
  const max = Math.max(...data) * 1.1,
    w = 100 / Math.max(1, data.length - 1);
  const pts = data.map((v, i) => `${(i * w).toFixed(1)},${(30 - (v / max) * 28).toFixed(1)}`).join(" ");
  return (
    <svg
      className="mc-spark"
      viewBox="0 0 100 30"
      preserveAspectRatio="none"
      aria-label="Recent replies, tokens per second"
    >
      <polyline points={pts} fill="none" stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

export function Bar({ v, max, warn = 0.8 }) {
  const p = max ? Math.min(1, v / max) : 0;
  return (
    <div className="mc-bar">
      <i style={{ width: `${(p * 100).toFixed(1)}%` }} className={p > warn ? "hot" : ""} />
    </div>
  );
}

export default function ModelStats({ s, llm, onStart, onStop, busyStart }) {
  const on = s && s.state !== "off";
  const writing = s?.state === "generating";
  const speed = writing ? s.live?.tok_s : s?.last?.decode_tok_s;
  return (
    <aside className="mc-side">
      <div className="mc-box">
        <div className="mc-row">
          <span
            className={`dot ${!on ? "bad" : writing || s.state === "reading" ? "busy" : s.state === "loading" ? "busy" : "ok"}`}
          />
          <b>{on ? STATE[s.state] || s.state : llm?.state === "loading" ? "Starting…" : "Off"}</b>
          <span className="sp" />
          {llm?.can_start &&
            (on && s.state !== "loading" ? (
              llm.ours && (
                <button className="btn sm" onClick={onStop}>
                  Stop
                </button>
              )
            ) : (
              <button className="btn sm acc" onClick={onStart} disabled={busyStart || llm.state === "loading"}>
                {busyStart || llm.state === "loading" ? <span className="spin" /> : "▶ Start"}
              </button>
            ))}
        </div>
        <div className="mc-model" title={s?.model || ""}>
          {s?.model
            ? s.model
                .split(/[\\/]/)
                .pop()
                .replace(/\.(basalt|gguf)$/, "")
            : "No model"}
        </div>
        {(s?.state === "loading" || llm?.state === "loading") && (
          <>
            <Bar v={s?.load_pct ?? llm?.percent ?? 0} max={100} warn={2} />
            <div className="mc-dim mc-log">
              {s?.load_pct != null ? `${Math.round(s.load_pct)}% loaded` : llm?.log || "starting"}
            </div>
          </>
        )}
        {llm?.state === "crashed" && <div className="down mc-log">{llm.log || "It stopped."}</div>}
      </div>

      <div className="mc-box">
        <div className="mc-k">{writing ? "Speed now" : "Last reply"}</div>
        <div className="mc-big">
          {speed != null ? speed : "—"}
          <small> tok/s</small>
        </div>
        <Spark data={s?.recent} />
        <div className="mc-grid">
          <span>First token</span>
          <b>{s?.last?.ttft_s != null ? `${s.last.ttft_s}s` : "—"}</b>
          <span>Prompt read</span>
          <b>{s?.last?.prefill_tok_s != null ? `${k(Math.round(s.last.prefill_tok_s))}/s` : "—"}</b>
          <span>Best</span>
          <b>{s?.best != null ? `${s.best} tok/s` : "—"}</b>
          {s?.last?.draft_accept != null && (
            <>
              <span>Drafts kept</span>
              <b>{s.last.draft_accept}%</b>
            </>
          )}
        </div>
      </div>

      {s?.gpu && (
        <div className="mc-box">
          <div className="mc-k">
            GPU <span className="mc-dim">{s.gpu.name?.replace(/NVIDIA (GeForce )?/, "")}</span>
          </div>
          <div className="mc-row mc-sm">
            <span>VRAM</span>
            <span className="sp" />
            <b>
              {(s.gpu.used_mib / 1024).toFixed(1)} / {(s.gpu.total_mib / 1024).toFixed(0)} GB
            </b>
          </div>
          <Bar v={s.gpu.used_mib} max={s.gpu.total_mib} warn={2} /* Basalt fills VRAM on purpose */ />
          <div className="mc-grid">
            <span>Load</span>
            <b>{s.gpu.util != null ? `${s.gpu.util}%` : "—"}</b>
            <span>Temp</span>
            <b>{s.gpu.temp != null ? `${s.gpu.temp}°C` : "—"}</b>
            <span>Power</span>
            <b>{s.gpu.power != null ? `${Math.round(s.gpu.power)} W` : "—"}</b>
            {s.ram && (
              <>
                <span>RAM</span>
                <b>
                  {s.ram.used_gib} / {s.ram.total_gib} GB
                </b>
              </>
            )}
          </div>
        </div>
      )}

      {s?.totals && (
        <div className="mc-box">
          <div className="mc-k">
            Since start <span className="mc-dim">{dur(s.uptime_s)}</span>
          </div>
          <div className="mc-grid">
            <span>Replies</span>
            <b>{s.totals.requests ?? "—"}</b>
            <span>Read</span>
            <b>{k(s.totals.prompt)} tok</b>
            <span>Written</span>
            <b>{k(s.totals.output)} tok</b>
            <span>Cache reuse</span>
            <b>{s.totals.cache_hit_pct != null ? `${s.totals.cache_hit_pct}%` : "—"}</b>
          </div>
        </div>
      )}
    </aside>
  );
}
