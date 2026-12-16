"use client";
// Page preferences (look, layout, cards, tabs): kept in localStorage and synced to the server (/api/ui) for every device.
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { api } from "./api";

export const CARDS = {
  now: "Now",
  inbox: "Decisions",
  agent: "Autopilot",
  brief: "Brief",
  tasks: "To do",
  calendar: "Calendar",
  email: "Email",
  news: "News",
  alerts: "Alerts",
  notes: "Agent notes",
};

export const ACCENTS = {
  orange: "#f97316",
  amber: "#ea7a00",
  yellow: "#eab308",
  green: "#16a34a",
  teal: "#0f9f8f",
  blue: "#2563eb",
  indigo: "#4f46e5",
  violet: "#7c3aed",
  pink: "#db2777",
  rose: "#e11d48",
  slate: "#475569",
};

// Look presets. bold = the thick-ink neo-brutalist skin; clean = soft cards, hairlines; mono = terminal-ish.
export const STYLES = [
  ["clean", "Clean"],
  ["bold", "Bold"],
  ["mono", "Mono"],
];
export const FONTS = [
  ["auto", "Style default"],
  ["inter", "Inter"],
  ["grotesk", "Grotesk"],
  ["mono", "Mono"],
  ["serif", "Serif"],
];
export const RADII = [
  ["sharp", "Sharp"],
  ["soft", "Soft"],
  ["round", "Round"],
];
export const TABS = [
  ["today", "Today"],
  ["heatmap", "Markets"],
  ["chat", "Chat"],
];
export const MKT = {
  heatmap: "Heatmap",
  studio: "Research studio",
  portfolio: "Portfolio + lists",
  desk: "Feeds (news, events, moves, filings, ideas)",
  thesis: "Options thesis",
  signals: "Signal lab",
  journal: "Decision journal",
};

// Today is a grid of widgets, 6 columns wide. w = columns (2-6), h = rows (56px each).
export const COLS = 6;
export const WIDGETS = [
  { id: "now", w: 4, h: 4 },
  { id: "inbox", w: 2, h: 4 },
  { id: "agent", w: 6, h: 7 },
  { id: "notes", w: 6, h: 8 },
  { id: "brief", w: 4, h: 10 },
  { id: "news", w: 2, h: 10 },
  { id: "tasks", w: 4, h: 10 },
  { id: "email", w: 2, h: 5 },
  { id: "calendar", w: 2, h: 5 },
  { id: "alerts", w: 6, h: 4 },
];

export const DEFAULTS = {
  style: "clean",
  theme: "auto", // auto | light | dark
  accent: "orange",
  accentHex: "#f97316", // used when accent = "custom"
  font: "auto",
  radius: "soft",
  density: "comfortable", // comfortable | compact
  glow: false, // soft colour wash behind the page
  name: "Vivaan",
  stats: true,
  seconds: true,
  newsCount: 10,
  widgets: WIDGETS,
  layoutV: 6,
  agentLayout: true, // the autopilot orders Today's cards by what matters now
  hidden: [],
  tabs: TABS.map(([k]) => k), // shown tabs, in order
  startTab: "today",
  mktHidden: [],
  chatStats: true, // model speed pill in Chat
  chatWide: false, // wider message column
};

const CACHE = "dash-ui";

/** Merge saved prefs onto defaults and make sure every widget appears exactly once with a sane size. */
export function normalize(p) {
  p = { ...(p || {}) };
  if ((p.layoutV || 1) < 3) {
    p.widgets = WIDGETS;
  }
  delete p.left;
  delete p.right;
  delete p.bottom;
  const v4 = (p.layoutV || 1) < 4; // v4: Now + Decisions cards go on top
  const v5 = (p.layoutV || 1) < 5; // v5: Agent notes move up under Now/Decisions, full width
  const v6 = (p.layoutV || 1) < 6; // v6: the Autopilot card goes under Now/Decisions
  const out = { ...DEFAULTS, ...p, layoutV: 6 };
  const seen = new Set();
  const clamp = (v, lo, hi, d) => (Number.isFinite(+v) ? Math.min(hi, Math.max(lo, Math.round(+v))) : d);
  out.widgets = (Array.isArray(out.widgets) ? out.widgets : [])
    .filter((x) => x && CARDS[x.id] && !seen.has(x.id) && seen.add(x.id))
    .map((x) => {
      const d = WIDGETS.find((y) => y.id === x.id);
      return { id: x.id, w: clamp(x.w, 2, COLS, d.w), h: clamp(x.h, 2, 18, d.h) };
    });
  const missing = WIDGETS.filter((d) => !seen.has(d.id)).map((d) => ({ ...d }));
  out.widgets = v4
    ? [
        ...missing.filter((d) => ["now", "inbox"].includes(d.id)),
        ...out.widgets,
        ...missing.filter((d) => !["now", "inbox"].includes(d.id)),
      ]
    : [...out.widgets, ...missing];
  if (v5) {
    const n = out.widgets.find((w) => w.id === "notes");
    if (n) {
      out.widgets = out.widgets.filter((w) => w.id !== "notes");
      const at = Math.max(...["now", "inbox"].map((k) => out.widgets.findIndex((w) => w.id === k))) + 1;
      out.widgets.splice(at, 0, { ...n, w: 6, h: Math.max(n.h, 8) });
    }
  }
  if (v6) {
    const a = out.widgets.find((w) => w.id === "agent");
    out.widgets = out.widgets.filter((w) => w.id !== "agent");
    const at = Math.max(...["now", "inbox"].map((k) => out.widgets.findIndex((w) => w.id === k))) + 1;
    out.widgets.splice(at, 0, a || { id: "agent", w: 6, h: 7 });
  }
  out.hidden = (Array.isArray(out.hidden) ? out.hidden : []).filter((k) => CARDS[k]);
  if (v6) out.hidden = out.hidden.filter((k) => k !== "agent");
  if (v5) out.hidden = out.hidden.filter((k) => k !== "notes");
  if (!ACCENTS[out.accent] && out.accent !== "custom") out.accent = DEFAULTS.accent;
  if (!/^#[0-9a-f]{6}$/i.test(out.accentHex || "")) out.accentHex = DEFAULTS.accentHex;
  if (!STYLES.some(([k]) => k === out.style)) out.style = DEFAULTS.style;
  if (!FONTS.some(([k]) => k === out.font)) out.font = "auto";
  if (!RADII.some(([k]) => k === out.radius)) out.radius = "soft";
  const known = TABS.map(([k]) => k);
  out.tabs = (Array.isArray(out.tabs) ? out.tabs : known).filter((k, i, a) => known.includes(k) && a.indexOf(k) === i);
  if (!out.tabs.length) out.tabs = ["today"];
  if (!out.tabs.includes(out.startTab)) out.startTab = out.tabs[0];
  out.mktHidden = (Array.isArray(out.mktHidden) ? out.mktHidden : []).filter((k) => MKT[k]);
  return out;
}

export const accentOf = (p) => (p.accent === "custom" ? p.accentHex : ACCENTS[p.accent]);

/** Put the look on <html> so CSS can react. layout.jsx runs the same thing inline before first paint. */
export function applyToDocument(p) {
  const el = document.documentElement;
  if (p.theme === "auto") el.removeAttribute("data-theme");
  else el.setAttribute("data-theme", p.theme);
  el.setAttribute("data-density", p.density);
  el.setAttribute("data-style", p.style);
  el.setAttribute("data-font", p.font);
  el.setAttribute("data-radius", p.radius);
  el.toggleAttribute("data-glow", !!p.glow);
  el.style.setProperty("--acc-base", accentOf(p));
}

const Ctx = createContext(null);
export const usePrefs = () => useContext(Ctx);

export function PrefsProvider({ children }) {
  const [prefs, setPrefs] = useState(DEFAULTS);
  const timer = useRef(null);

  useEffect(() => {
    try {
      const cached = localStorage.getItem(CACHE);
      if (cached) setPrefs(normalize(JSON.parse(cached)));
    } catch {}
    api("/api/ui")
      .then((p) => {
        if (p && Object.keys(p).length) setPrefs(normalize(p));
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    applyToDocument(prefs);
  }, [prefs]);

  const update = useCallback((patch) => {
    setPrefs((cur) => {
      const next = normalize({ ...cur, ...(typeof patch === "function" ? patch(cur) : patch) });
      try {
        localStorage.setItem(CACHE, JSON.stringify(next));
      } catch {}
      clearTimeout(timer.current);
      timer.current = setTimeout(() => api("/api/ui", "POST", next).catch(() => {}), 400);
      return next;
    });
  }, []);

  return <Ctx.Provider value={{ prefs, update }}>{children}</Ctx.Provider>;
}
