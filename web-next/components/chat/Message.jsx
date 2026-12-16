"use client";
// Pieces of a chat message: thinking, tool-call cards (with Approve / Deny), the edit box, and Copy.
import { useState } from "react";

export function Think({ text, live }) {
  const [open, setOpen] = useState(false);
  return (
    <div className={`mc-think ${open || live ? "open" : ""}`}>
      <button className="link" onClick={() => setOpen(!open)}>
        {live ? "Thinking…" : open ? "▾ Thinking" : "▸ Thinking"}
      </button>
      {(open || live) && <div className="mc-think-t">{text}</div>}
    </div>
  );
}

const TOOL_STATE = {
  pending: "waiting for you",
  running: "running…",
  ok: "done",
  error: "failed",
  denied: "denied",
  blocked: "blocked",
};

export function ToolCard({ t, decide }) {
  const [open, setOpen] = useState(false);
  const args = JSON.stringify(t.args || {}, null, 1);
  const brief = Object.values(t.args || {})
    .map(String)
    .join(" · ")
    .slice(0, 90);
  return (
    <div className={`mc-tool ${t.status}`}>
      <button className="mc-tool-h" onClick={() => setOpen(!open)}>
        <span className="mc-tool-n">{t.tool}</span>
        <span className="mc-tool-a">{brief}</span>
        <span className={`mc-tool-s ${t.status}`}>
          {t.status === "running" && <span className="spin" />}
          {TOOL_STATE[t.status] || t.status}
        </span>
      </button>
      {(open || t.status === "pending") && (
        <div className="mc-tool-b">
          {t.tool === "escalate_to_claude" ? (
            <>
              <div className="mc-dim">Prompt that will be sent to Claude:</div>
              <pre>{t.args?.prompt}</pre>
            </>
          ) : (
            args !== "{}" && <pre>{args}</pre>
          )}
          {t.reason && <div className="warn">{t.reason}</div>}
          {t.tainted && t.status === "pending" && (
            <div className="warn">⚠ Asked for after reading outside content (web, email, files)</div>
          )}
          {t.result && (
            <>
              <div className="mc-dim">Result</div>
              <pre>{t.result}</pre>
            </>
          )}
        </div>
      )}
      {t.status === "pending" && (
        <div className="mc-tool-act">
          <button className="btn sm acc" onClick={() => decide(t.id, "approve")}>
            Approve
          </button>
          <button className="btn sm hot" onClick={() => decide(t.id, "deny")}>
            Deny
          </button>
          {t.tool !== "escalate_to_claude" && !t.tainted && (
            <button className="btn sm" onClick={() => decide(t.id, "approve_all")}>
              Always this chat
            </button>
          )}
        </div>
      )}
    </div>
  );
}

// several tool calls in a row fold into one line ("Used 3 tools"); one waiting for your approval always shows on its own
export function ToolGroup({ tools, decide, live }) {
  const [open, setOpen] = useState(false);
  const running = tools.find((t) => t.status === "running");
  const failed = tools.filter((t) => ["error", "denied", "blocked"].includes(t.status)).length;
  const names = [...new Set(tools.map((t) => t.tool))];
  if (tools.length === 1 && (open || tools[0].status === "pending")) return <ToolCard t={tools[0]} decide={decide} />;
  return (
    <div className={`mc-tg ${open ? "open" : ""}`}>
      <button className="mc-tg-h" onClick={() => setOpen(!open)} aria-expanded={open}>
        {running && live ? <span className="spin" /> : <span className="mc-tg-dot" />}
        <span>
          {running && live ? `Running ${running.tool}` : `Used ${tools.length} tool${tools.length > 1 ? "s" : ""}`}
        </span>
        <span className="mc-tg-n">
          {names.slice(0, 4).join(", ")}
          {names.length > 4 ? ` +${names.length - 4}` : ""}
        </span>
        {failed > 0 && <span className="down">{failed} failed</span>}
        <span className="mc-tg-c">{open ? "▾" : "▸"}</span>
      </button>
      {open && (
        <div className="mc-tg-b">
          {tools.map((t, i) => (
            <ToolCard key={t.id || i} t={t} decide={decide} />
          ))}
        </div>
      )}
    </div>
  );
}

/** Steps -> render blocks: runs of tool calls grouped (pending ones split out so Approve/Deny is always visible). */
export function blocks(steps) {
  const out = [];
  for (const st of steps || []) {
    const last = out[out.length - 1];
    if (st.kind === "tool" && st.status !== "pending" && last?.kind === "tools") last.tools.push(st);
    else if (st.kind === "tool" && st.status !== "pending") out.push({ kind: "tools", tools: [st] });
    else out.push(st);
  }
  return out;
}

// a long message you wrote folds after ~10 lines
export function UserText({ text }) {
  const [more, setMore] = useState(false);
  const long = text.length > 700 || text.split("\n").length > 10;
  return (
    <div className={`cx-bub ${long && !more ? "fold" : ""}`}>
      {text}
      {long && (
        <button className="cx-more" onClick={() => setMore(!more)}>
          {more ? "Show less" : "Show more"}
        </button>
      )}
    </div>
  );
}

// an assistant reply = steps in order: text (with its thinking), tool calls, notes
export const textOf = (m) =>
  m.content ??
  (m.steps || [])
    .filter((x) => x.kind === "text")
    .map((x) => x.text)
    .join("\n\n")
    .trim();

export function Editor({ value, onSave, onCancel, saveLabel }) {
  const [v, setV] = useState(value);
  return (
    <div className="mc-edit">
      <textarea
        className="input"
        autoFocus
        rows={Math.min(12, Math.max(2, v.split("\n").length))}
        value={v}
        onChange={(e) => setV(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") onCancel();
          if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) onSave(v);
        }}
      />
      <div className="mc-edit-act">
        <button className="btn sm" onClick={onCancel}>
          Cancel
        </button>
        <button className="btn sm acc" disabled={!v.trim()} onClick={() => onSave(v)}>
          {saveLabel}
        </button>
      </div>
    </div>
  );
}

export function Copy({ text }) {
  const [ok, setOk] = useState(false);
  return (
    <button
      onClick={() => {
        navigator.clipboard?.writeText(text);
        setOk(true);
        setTimeout(() => setOk(false), 1200);
      }}
    >
      {ok ? "Copied" : "Copy"}
    </button>
  );
}
