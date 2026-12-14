// Start a Hermes job (POST /api/jobs) and wait for its note. Notes: /api/notes, written by agent/agents/jobs.py.
import { api } from "./api";

export const startJob = (kind, extra = {}) => api("/api/jobs", "POST", { kind, ...extra });

/** Poll a note until it is done or failed (every 4 s, gives up after 15 min). Calls onUpdate(note) each time. */
export async function waitNote(id, onUpdate, signal) {
  for (let i = 0; i < 225; i++) {
    if (signal?.aborted) return null;
    let n;
    try { n = await api(`/api/notes/${id}`); } catch { n = null; }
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
