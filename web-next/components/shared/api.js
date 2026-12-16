// Fetch helpers for the dashboard's /api routes, plus small date formatters used across the page.
// Paths are made relative ("/api/x" -> "./api/x") so the page also works behind a reverse proxy that mounts it
// under a prefix (Tailscale serve /hermes/ -> 127.0.0.1:8787). Never hardcode a host or port here.
export const rel = (p) => (p.startsWith("/") && !p.startsWith("//") ? "." + p : p);

export async function api(path, method = "GET", body) {
  const r = await fetch(rel(path), {
    method,
    headers: { "X-Dash": "1", ...(body ? { "Content-Type": "application/json" } : {}) }, // X-Dash: see routes/power.py
    body: body ? JSON.stringify(body) : undefined,
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || r.statusText);
  return j;
}

/** POST and read Server-Sent Events. Calls onEvent(obj) for each `data:` line. */
export async function stream(path, body, onEvent, signal) {
  const r = await fetch(rel(path), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (!r.ok) {
    const j = await r.json().catch(() => ({}));
    throw new Error(j.detail || r.statusText);
  }
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, i);
      buf = buf.slice(i + 2);
      for (const line of chunk.split("\n")) {
        if (line.startsWith("data:")) onEvent(JSON.parse(line.slice(5)));
      }
    }
  }
}

export function due(d) {
  if (!d) return null;
  return new Date(d.length <= 10 ? d + "T23:59" : d);
}

export function label(d) {
  const t = due(d);
  if (!t) return "";
  const days = Math.round((new Date(t.toDateString()) - new Date(new Date().toDateString())) / 864e5);
  const time = d.length > 10 ? t.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "";
  if (days < 0) return `${-days}d overdue`;
  if (days === 0) return `today ${time}`.trim();
  if (days === 1) return `tomorrow ${time}`.trim();
  if (days < 7) return `${t.toLocaleDateString([], { weekday: "short" })} ${time}`.trim();
  return t.toLocaleDateString([], { month: "short", day: "numeric" });
}

export const fmtDate = (d) => new Date(d).toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" });

// Start a Hermes job (POST /api/jobs) and wait for its note. Notes: /api/notes, written by agent/agents/jobs.py.

export const startJob = (kind, extra = {}) => api("/api/jobs", "POST", { kind, ...extra });

/** Poll a note until it is done or failed (every 4 s, gives up after 15 min). Calls onUpdate(note) each time. */
export async function waitNote(id, onUpdate, signal) {
  for (let i = 0; i < 225; i++) {
    if (signal?.aborted) return null;
    let n;
    try {
      n = await api(`/api/notes/${id}`);
    } catch {
      n = null;
    }
    if (n) {
      onUpdate?.(n);
      if (n.status === "done" || n.status === "error") return n;
    }
    await new Promise((r) => setTimeout(r, 4000));
  }
  return null;
}

export function ago(at) {
  const m = Math.round((Date.now() - new Date(at)) / 6e4);
  if (!(m >= 0)) return "";
  return m < 60 ? `${Math.max(1, m)}m` : m < 1440 ? `${Math.round(m / 60)}h` : `${Math.round(m / 1440)}d`;
}
