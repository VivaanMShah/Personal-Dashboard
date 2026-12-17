"use client";
// The Chat tab: a searchable chat list (grouped by date) and a centred conversation with one composer at the bottom.
// Modes: Chat, Research, Think (Hermes) and Code (OpenCode in the chat's folder). The model's speed/GPU stats live in a pill.
// Messages go to /api/agent/chat (agent/hermes/, streamed); chats are saved through /api/chats. Each chat remembers its Code folder (`cwd`)
// and its Hermes session (`agent_session`). The list also shows Hermes sessions not opened here yet (/api/agent/hermes), so it
// matches `hermes sessions list`; ones started elsewhere (CLI, Discord) are read-only copies (`from_session`) that continue in a new session.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { api, stream } from "../shared/api";
import Markdown from "../shared/Markdown";
import { usePrefs } from "../shared/prefs";
import { useName } from "../shared/ui";
import { blocks, Copy, Editor, textOf, Think, ToolCard, ToolGroup, UserText } from "./Message";
import ModelStats, { k } from "./ModelStats";

// Chats are saved as files on the PC (data/chats/, via /api/chats); this browser keeps a copy in localStorage.
const KEY = "dash-chats";
const newChat = () => ({ id: Date.now().toString(36), title: "New chat", messages: [], ctx: 0, at: Date.now() });
const localChats = () => {
  try {
    return JSON.parse(localStorage.getItem(KEY)) || [];
  } catch {
    return [];
  }
};
const clean = (c) => ({ ...c, messages: c.messages.map(({ live, ...m }) => m) });
// server files + this browser's copy, by id; whichever was changed last wins
const merge = (server, local) => {
  const by = new Map(server.map((c) => [c.id, c]));
  for (const c of local) if (!by.has(c.id) || (c.at || 0) > (by.get(c.id).at || 0)) by.set(c.id, c);
  return [...by.values()].sort((a, b) => (b.at || 0) - (a.at || 0));
};

const MODES = [
  ["chat", "Chat", "Quick answers, your dashboard data, web search"],
  ["research", "Research", "Searches, reads sources and cites them"],
  ["think", "Think", "Reasons carefully: slower, for hard problems"],
  ["code", "Code", "OpenCode in a folder: reads and edits code, asks before every edit and command"],
];
const SUGGEST = {
  chat: [
    ["Plan", "What's due this week?"],
    ["Inbox", "Summarize my unread email"],
    ["Money", "How's my portfolio doing today?"],
    ["News", "What's the biggest news right now?"],
  ],
  research: [
    ["Earnings", "Research Nvidia's next earnings: what matters?"],
    ["Compare", "Compare SOFI and HOOD as businesses"],
    ["Macro", "What's driving oil prices this month?"],
    ["Fed", "Explain the latest Fed decision and its effects"],
  ],
  think: [
    ["Week", "Help me plan my week around my deadlines"],
    ["Thesis", "Poke holes in my investing thesis for AMD"],
    ["Goal", "Break a big goal into a 30-day plan"],
    ["Decide", "Help me decide between two options"],
  ],
  code: [
    ["Map", "Explain how this project is laid out"],
    ["Bugs", "Find likely bugs in the last changed files"],
    ["Build", "Add a small feature: describe it and I'll build it"],
    ["Tests", "Write tests for the main module"],
  ],
};
const STATE = {
  generating: "Writing",
  reading: "Reading",
  loading: "Loading",
  idle: "Ready",
  asleep: "Asleep",
  unloaded: "Unloaded",
  off: "Off",
};

const DAY = 864e5;
function group(at) {
  const d = new Date(at),
    t = new Date();
  t.setHours(0, 0, 0, 0);
  if (d >= t) return "Today";
  if (d >= t - DAY) return "Yesterday";
  if (d >= t - 7 * DAY) return "Previous 7 days";
  if (d >= t - 30 * DAY) return "Previous 30 days";
  return "Older";
}

function Ring({ v, max }) {
  const p = max ? Math.min(1, v / max) : 0,
    r = 8,
    c = 2 * Math.PI * r;
  return (
    <svg className={`cx-ring ${p > 0.8 ? "hot" : ""}`} width="22" height="22" viewBox="0 0 22 22" aria-hidden>
      <circle cx="11" cy="11" r={r} fill="none" strokeWidth="3" className="bg" />
      <circle
        cx="11"
        cy="11"
        r={r}
        fill="none"
        strokeWidth="3"
        strokeDasharray={`${(p * c).toFixed(1)} ${c}`}
        transform="rotate(-90 11 11)"
      />
    </svg>
  );
}

const Ico = {
  side: (
    <svg
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
    >
      <rect x="3" y="4" width="18" height="16" rx="3" />
      <path d="M9 4v16" />
    </svg>
  ),
  plus: (
    <svg
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinecap="round"
    >
      <path d="M12 5v14M5 12h14" />
    </svg>
  ),
  up: (
    <svg
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.4"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M12 19V5M5 12l7-7 7 7" />
    </svg>
  ),
  stop: (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor">
      <rect x="5" y="5" width="14" height="14" rx="2" />
    </svg>
  ),
  down: (
    <svg
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.4"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M12 5v14M5 12l7 7 7-7" />
    </svg>
  ),
};

export default function ChatTab() {
  const { prefs } = usePrefs();
  const name = useName();
  const [chats, setChats] = useState(null);
  const [cur, setCur] = useState(null);
  const [text, setText] = useState("");
  const [side, setSide] = useState(true); // chat list open (desktop); on phones it's a drawer
  const [phone, setPhone] = useState(false);
  const [touch, setTouch] = useState(false);
  const [q, setQ] = useState(""); // search in the list
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [s, setS] = useState(null);
  const [llm, setLlm] = useState(null);
  const [busyStart, setBusyStart] = useState(false);
  const [mode, setMode] = useState("chat");
  const [codeDir, setCodeDir] = useState("C:\\Github"); // default Code folder, from /api/agent/status
  const [editing, setEditing] = useState(null); // index of the message being edited
  const [renaming, setRenaming] = useState(null); // "list:<id>" or "head:<id>": where a name is being typed
  const [pop, setPop] = useState(false); // model stats popover
  const [atEnd, setAtEnd] = useState(true);
  const [olderOpen, setOlderOpen] = useState(false); // Hermes sessions not opened here
  const abort = useRef(null);
  const thread = useRef(null);
  const box = useRef(null);
  const sending = useRef(null); // chat id with a reply in flight
  const saved = useRef(new Map()); // chat id -> `at` last written to disk
  const [saveErr, setSaveErr] = useState(false);
  const [hermes, setHermes] = useState([]); // Hermes' own sessions: [{id, title, source, acp, updated}]
  const [opening, setOpening] = useState(null); // Hermes session id being loaded
  const drafts = useRef(new Map()); // chat id -> unsent text, so switching chats doesn't lose what you were typing
  const prevCur = useRef(null);
  useEffect(() => {
    if (prevCur.current) drafts.current.set(prevCur.current, text);
    prevCur.current = cur;
    if (cur != null) setText(drafts.current.get(cur) || "");
  }, [cur]);

  useEffect(() => {
    const mq = window.matchMedia("(max-width: 760px)");
    const set = () => {
      setPhone(mq.matches);
      setSide(!mq.matches && localStorage.getItem("chat-side") !== "0");
    };
    set();
    mq.addEventListener("change", set);
    setTouch(window.matchMedia("(hover: none) and (pointer: coarse)").matches);
    const local = localChats();
    const open = (c) => {
      const list = c.length ? c : [newChat()];
      setChats(list);
      setCur(list[0].id);
    };
    api("/api/chats")
      .then((r) => {
        (r.chats || []).forEach((c) => saved.current.set(c.id, c.at));
        const gone = new Set(r.deleted || []); // deleted on the PC (or from another device): don't bring them back from this browser's copy
        open(
          merge(
            r.chats || [],
            local.filter((c) => !gone.has(c.id)),
          ),
        ); // anything only in this browser gets written to disk by the save effect below
      })
      .catch(() => {
        setSaveErr(true);
        open(local);
      });
    try {
      const m = localStorage.getItem("chat-mode");
      if (MODES.some(([x]) => x === m)) setMode(m);
    } catch {}
    api("/api/agent/status")
      .then((r) => r.code_dir && setCodeDir(r.code_dir))
      .catch(() => {});
    loadHermes();
    const t = setInterval(loadHermes, 30000);
    return () => {
      clearInterval(t);
      mq.removeEventListener("change", set);
    };
  }, []);
  const loadHermes = () =>
    api("/api/agent/hermes")
      .then((r) => setHermes(r.sessions || []))
      .catch(() => {});
  // linked chats take Hermes' title (until you rename them here)
  useEffect(() => {
    if (!hermes.length) return;
    const by = new Map(hermes.map((h) => [h.id, h]));
    setChats(
      (cs) =>
        cs &&
        (cs.some(
          (c) =>
            !c.named &&
            by.get(c.agent_session) &&
            by.get(c.agent_session).title !== c.title &&
            by.get(c.agent_session).title !== "Untitled",
        )
          ? cs.map((c) => {
              const h = by.get(c.agent_session);
              return h && !c.named && h.title !== "Untitled" ? { ...c, title: h.title } : c;
            })
          : cs),
    );
  }, [hermes]);
  useEffect(() => {
    if (chats)
      try {
        localStorage.setItem(KEY, JSON.stringify(chats.slice(0, 40).map(clean)));
      } catch {}
  }, [chats]);
  // write changed chats to disk ~1s after the last change (so a streaming reply isn't saved on every word)
  useEffect(() => {
    if (!chats) return;
    const t = setTimeout(() => {
      for (const c of chats) {
        if (!c.messages.length || saved.current.get(c.id) === c.at) continue;
        const at = c.at;
        api(`/api/chats/${c.id}`, "PUT", clean(c))
          .then(() => {
            saved.current.set(c.id, at);
            setSaveErr(false);
          })
          .catch(() => setSaveErr(true));
      }
    }, 1000);
    return () => clearTimeout(t);
  }, [chats]);

  // stats: every second while it works, every 4s otherwise
  const poll = () =>
    Promise.all([
      api("/api/model/stats")
        .then(setS)
        .catch(() => setS({ state: "off" })),
      api("/api/llm")
        .then(setLlm)
        .catch(() => {}),
    ]);
  const hot =
    busy || s?.state === "generating" || s?.state === "reading" || s?.state === "loading" || llm?.state === "loading";
  useEffect(() => {
    poll();
    const t = setInterval(poll, hot ? 1000 : 4000);
    return () => clearInterval(t);
  }, [hot]);

  const chat = chats?.find((c) => c.id === cur);
  const ready = s && !["off", "loading", "unloaded"].includes(s.state);
  const patch = (id, fn) => setChats((cs) => cs.map((c) => (c.id === id ? { ...fn(c), at: Date.now() } : c)));
  // follow the reply only while you're at the bottom; scrolling up to read stops the jumping
  useEffect(() => {
    if (editing == null && atEnd) thread.current?.scrollTo(0, thread.current.scrollHeight);
  }, [chat?.messages, editing]);
  useEffect(() => {
    setAtEnd(true);
    requestAnimationFrame(() => thread.current?.scrollTo(0, thread.current.scrollHeight));
  }, [cur]);
  const onScroll = () => {
    const el = thread.current;
    if (el) setAtEnd(el.scrollHeight - el.scrollTop - el.clientHeight < 80);
  };
  const toEnd = () => thread.current?.scrollTo({ top: thread.current.scrollHeight, behavior: "smooth" });
  // the composer grows with what you type (up to ~9 lines)
  useLayoutEffect(() => {
    const el = box.current;
    if (el) {
      el.style.height = "auto";
      el.style.height = Math.min(220, el.scrollHeight) + "px";
    }
  }, [text]);

  // send `q` after `base` (the messages kept before it): used by Send, Edit & resend and Regenerate
  const run = async (base, q) => {
    if (!chat || busy) return;
    const id = chat.id;
    setErr("");
    setBusy(true);
    setEditing(null);
    setAtEnd(true);
    sending.current = id;
    const history = base
      .filter((m) => !m.note)
      .map((m) => ({ role: m.role, content: m.role === "user" ? m.content : textOf(m) }));
    patch(id, (c) => ({
      ...c,
      title: base.length || c.named ? c.title : q.slice(0, 40),
      messages: [...base, { role: "user", content: q }, { role: "assistant", steps: [], live: true, mode }],
    }));
    const upd = (fn) =>
      patch(id, (c) => {
        const m = [...c.messages];
        m[m.length - 1] = fn(m[m.length - 1]);
        return { ...c, messages: m };
      });
    const step = (fn) =>
      upd((m) => {
        const st = [...(m.steps || [])];
        const last = st[st.length - 1];
        if (last?.kind === "text") st[st.length - 1] = fn(last);
        else st.push(fn({ kind: "text", text: "", think: "" }));
        return { ...m, steps: st };
      });
    const note = (v, cls = "") => upd((m) => ({ ...m, steps: [...(m.steps || []), { kind: "note", text: v, cls }] }));
    abort.current = new AbortController();
    let ended = false;
    try {
      const cwd = mode === "code" ? chat.cwd || codeDir : undefined;
      const agent_session = mode === "code" ? undefined : chat.agent_session;
      await stream(
        "/api/agent/chat",
        { session: id, message: q, mode, cwd, history, agent_session },
        (ev) => {
          if (["done", "denied", "stopped", "limit", "error"].includes(ev.type)) ended = true;
          if (ev.type === "think") step((x) => ({ ...x, think: x.think + ev.delta }));
          else if (ev.type === "text") step((x) => ({ ...x, text: x.text + ev.delta }));
          else if (ev.type === "tool")
            upd((m) => {
              const st = [...(m.steps || [])];
              const i = st.findIndex((x) => x.kind === "tool" && x.id === ev.id);
              if (i < 0) st.push({ kind: "tool", ...ev });
              else st[i] = { ...st[i], ...ev };
              return { ...m, steps: st };
            });
          else if (ev.type === "stats") {
            upd((m) => ({
              ...m,
              stats: {
                tok_s: ev.tps,
                ttft_s: ev.ttft,
                tokens: (m.stats?.tokens || 0) + (ev.tokens || 0),
                seconds: ev.secs,
              },
            }));
            if (ev.prompt_tokens) patch(id, (c) => ({ ...c, ctx: ev.prompt_tokens + (ev.tokens || 0) }));
          } else if (ev.type === "context") patch(id, (c) => ({ ...c, ctx: ev.used }));
          else if (ev.type === "session") patch(id, (c) => ({ ...c, agent_session: ev.agent_session }));
          else if (ev.type === "title") patch(id, (c) => (c.named ? c : { ...c, title: ev.title }));
          else if (ev.type === "denied") note(`Stopped: you denied ${ev.tool}.`);
          else if (ev.type === "stopped") note("Stopped.");
          else if (ev.type === "limit") note(`Hit the ${ev.steps}-step limit.`);
          else if (ev.type === "error") note(ev.message, "down");
        },
        abort.current.signal,
      );
      if (!ended) note("The connection dropped before the reply finished. Press Regenerate to try again.", "down");
    } catch (x) {
      if (x.name !== "AbortError") note(String(x.message || x), "down");
    }
    upd((m) => ({
      ...m,
      live: false,
      content: undefined,
      steps: (m.steps || []).filter((x) => x.kind !== "text" || x.text || x.think),
    }));
    sending.current = null;
    setBusy(false);
    poll();
    loadHermes();
  };
  const send = (e) => {
    e?.preventDefault();
    const v = text.trim();
    if (!v || busy || !chat || !ready) return;
    setText("");
    drafts.current.delete(chat.id);
    run(chat.messages, v);
  };
  const stop = () => {
    api("/api/agent/stop", "POST", { session: sending.current }).catch(() => {});
    setTimeout(() => abort.current?.abort(), 400);
  };
  const decide = (callId, decision) =>
    api("/api/agent/approve", "POST", { session: cur, call_id: callId, decision }).catch((x) => setErr(x.message));

  // ---- editing ----
  const msgs = chat?.messages || [];
  const editUser = (i, v) => run(msgs.slice(0, i), v.trim()); // edit & resend: everything after it is redone
  const editReply = (i, v) => {
    patch(cur, (c) => ({
      ...c,
      messages: c.messages.map((m, j) => (j === i ? { role: "assistant", content: v, stats: m.stats } : m)),
    }));
    setEditing(null);
  };
  const regenerate = (i) => {
    const u = msgs
      .slice(0, i)
      .map((m, j) => [m, j])
      .reverse()
      .find(([m]) => m.role === "user");
    if (u) run(msgs.slice(0, u[1]), u[0].content);
  };
  const remove = (i) =>
    patch(cur, (c) => ({
      ...c,
      ctx: 0,
      messages: c.messages.filter(
        (_, j) => j !== i && !(c.messages[i].role === "user" && j === i + 1 && c.messages[j].role === "assistant"),
      ),
    }));

  const add = () => {
    const blank = chats.find((c) => !c.messages.length);
    if (blank) setCur(blank.id);
    else {
      const c = newChat();
      setChats((cs) => [c, ...cs]);
      setCur(c.id);
    }
    setErr("");
    setEditing(null);
    if (phone) setSide(false);
    setTimeout(() => box.current?.focus(), 50);
  };
  const del = (id) => {
    const c = chats.find((x) => x.id === id);
    if (c?.agent_session && !window.confirm(`Delete "${c.title}"? It's deleted in Hermes too.`)) return;
    api("/api/agent/reset", "POST", { session: id, agent_session: c?.agent_session, delete: !!c?.agent_session })
      .then(loadHermes)
      .catch((x) => setErr(x.message));
    api(`/api/chats/${id}`, "DELETE").catch(() => {});
    saved.current.delete(id);
    setChats((cs) => {
      const n = cs.filter((x) => x.id !== id);
      if (!n.length) n.push(newChat());
      if (id === cur) setCur(n[0].id);
      return n;
    });
  };
  const rename = (id, t) => {
    const c = chats.find((x) => x.id === id);
    if (t?.trim() && t.trim() !== c?.title) {
      patch(id, (x) => ({ ...x, title: t.trim().slice(0, 60), named: true }));
      if (c?.agent_session)
        api("/api/agent/rename", "POST", { agent_session: c.agent_session, title: t.trim().slice(0, 60) })
          .then(loadHermes)
          .catch((x) => setErr(x.message));
    }
    setRenaming(null);
  };
  // open a Hermes session that isn't a chat here yet. ACP ones continue in place; others (CLI, Discord...) come in as a copy
  const openHermes = async (h) => {
    if (opening) return;
    setOpening(h.id);
    setErr("");
    setEditing(null);
    const c = { ...newChat(), title: h.title, at: (h.updated || 0) * 1000 };
    try {
      const r = await api("/api/agent/open", "POST", { session: c.id, agent_session: h.id, acp: h.acp });
      const m = r.messages || [];
      if (!r.linked)
        m.push({
          role: "assistant",
          note: true,
          content: `_Opened from Hermes (${h.source}). Replies here continue in a new Hermes session._`,
        });
      setChats((cs) => [{ ...c, messages: m, [r.linked ? "agent_session" : "from_session"]: h.id }, ...cs]);
      setCur(c.id);
      if (mode === "code") pickMode("chat");
      if (phone) setSide(false);
    } catch (x) {
      setErr(String(x.message || x));
    }
    setOpening(null);
  };
  // a linked chat that moved on in Hermes since we saved it: reload it when you open it
  const select = async (c) => {
    setCur(c.id);
    setErr("");
    setEditing(null);
    if (phone) setSide(false);
    const h = hermes.find((x) => x.id === c.agent_session);
    if (!h || busy || (h.updated || 0) * 1000 <= (c.at || 0) + 5000) return;
    try {
      const r = await api("/api/agent/open", "POST", { session: c.id, agent_session: h.id, acp: true });
      if (r.messages?.length)
        setChats((cs) => cs.map((x) => (x.id === c.id ? { ...x, messages: r.messages, at: h.updated * 1000 } : x)));
    } catch {}
  };
  // a plain function, not a component: a component defined in here would remount (and lose typing) every stats poll
  const nameBox = (c, cls) => (
    <input
      className={`input cx-rn ${cls || ""}`}
      autoFocus
      defaultValue={c.title}
      maxLength={60}
      aria-label="Chat name"
      onFocus={(e) => e.target.select()}
      onBlur={(e) => rename(c.id, e.target.value)}
      onKeyDown={(e) => {
        if (e.key === "Enter") rename(c.id, e.target.value);
        if (e.key === "Escape") setRenaming(null);
      }}
    />
  );
  const llmDo = async (what) => {
    setBusyStart(true);
    try {
      setLlm(await api(`/api/llm/${what}`, "POST"));
    } catch (x) {
      setErr(String(x.message || x));
    }
    setBusyStart(false);
    poll();
  };
  const pickMode = (m) => {
    setMode(m);
    try {
      localStorage.setItem("chat-mode", m);
    } catch {}
  };
  const toggleSide = () => {
    const v = !side;
    setSide(v);
    if (!phone)
      try {
        localStorage.setItem("chat-side", v ? "1" : "0");
      } catch {}
  };

  // keyboard: Ctrl+Shift+O new chat, Esc stops a reply, / focuses the box
  useEffect(() => {
    const on = (e) => {
      if (!thread.current?.offsetParent) return; // Chat tab hidden
      if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === "o") {
        e.preventDefault();
        add();
      } else if (e.key === "Escape" && busy) stop();
      else if (e.key === "/" && !/INPUT|TEXTAREA/.test(document.activeElement?.tagName || "")) {
        e.preventDefault();
        box.current?.focus();
      }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  });

  if (!chats)
    return (
      <div className="card">
        <div className="skel" />
      </div>
    );
  const max = s?.max_context;
  // until the model reports usage, estimate ~4 characters per token
  const used = chat?.ctx || Math.round(msgs.reduce((n, m) => n + (textOf(m)?.length || 0), 0) / 4);
  const here = new Set(chats.flatMap((c) => [c.agent_session, c.from_session]).filter(Boolean));
  const remote = hermes.filter((h) => !here.has(h.id));
  const ql = q.trim().toLowerCase();
  const hit = (c) =>
    !ql ||
    c.title.toLowerCase().includes(ql) ||
    (ql.length > 2 && c.messages?.some((m) => (textOf(m) || "").toLowerCase().includes(ql)));
  const shown = chats.filter((c) => (c.messages.length || c.id === cur) && hit(c)).sort((a, b) => b.at - a.at);
  const groups = [];
  for (const c of shown) {
    const g = group(c.at || 0);
    if (groups.at(-1)?.[0] !== g) groups.push([g, []]);
    groups.at(-1)[1].push(c);
  }
  const remoteShown = remote.filter((h) => !ql || h.title.toLowerCase().includes(ql));
  const speed = s?.state === "generating" ? s.live?.tok_s : s?.last?.decode_tok_s;
  const modeInfo = MODES.find(([x]) => x === mode);
  const lastA = msgs
    .map((m, i) => [m, i])
    .filter(([m]) => m.role === "assistant")
    .at(-1)?.[1];

  return (
    <section className={`cx ${side ? "side-on" : ""} ${prefs.chatWide ? "wide" : ""}`}>
      {phone && side && <div className="cx-veil" onClick={() => setSide(false)} />}
      <nav className="cx-side" aria-label="Chats">
        <div className="cx-side-top">
          <button className="cx-new" onClick={add}>
            {Ico.plus}
            <span>New chat</span>
            <kbd>Ctrl ⇧ O</kbd>
          </button>
          <button className="cx-ib" onClick={toggleSide} title="Hide chats" aria-label="Hide chats">
            {Ico.side}
          </button>
        </div>
        <input
          className="cx-search"
          placeholder="Search chats"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          aria-label="Search chats"
        />
        {saveErr && (
          <div
            className="cx-saveerr"
            title="Chats are kept in this browser for now and saved to data/chats/ once the server answers"
          >
            Not saved to disk yet
          </div>
        )}
        <div className="cx-list">
          {groups.map(([g, list]) => (
            <div key={g} className="cx-grp">
              <div className="cx-gh">{g}</div>
              {list.map((c) => (
                <div key={c.id} className={`cx-item ${c.id === cur ? "on" : ""}`}>
                  {renaming === `list:${c.id}` ? (
                    nameBox(c)
                  ) : (
                    <>
                      <button
                        className="cx-it"
                        onClick={() => select(c)}
                        onDoubleClick={() => setRenaming(`list:${c.id}`)}
                        title={c.title}
                      >
                        {sending.current === c.id && <span className="spin" />}
                        {c.title}
                      </button>
                      <span className="cx-acts">
                        <button
                          onClick={() => setRenaming(`list:${c.id}`)}
                          aria-label={`Rename ${c.title}`}
                          title="Rename"
                        >
                          ✎
                        </button>
                        <button onClick={() => del(c.id)} aria-label={`Delete ${c.title}`} title="Delete">
                          ✕
                        </button>
                      </span>
                    </>
                  )}
                </div>
              ))}
            </div>
          ))}
          {!groups.length && <div className="cx-none">{ql ? "No chats match." : "No chats yet."}</div>}
          {!!remoteShown.length && (
            <div className="cx-grp">
              <button
                className="cx-gh cx-gbtn"
                onClick={() => setOlderOpen(!olderOpen)}
                aria-expanded={olderOpen || !!ql}
              >
                {olderOpen || ql ? "▾" : "▸"} From Hermes ({remoteShown.length})
              </button>
              {(olderOpen || ql) &&
                remoteShown.map((h) => (
                  <div key={h.id} className="cx-item remote">
                    <button
                      className="cx-it"
                      onClick={() => openHermes(h)}
                      disabled={!!opening}
                      title={`${h.title}\nIn Hermes (${h.source}), not opened here yet`}
                    >
                      {opening === h.id && <span className="spin" />}
                      {h.title}
                      <span className="cx-src">{h.acp ? "hermes" : h.source}</span>
                    </button>
                  </div>
                ))}
            </div>
          )}
        </div>
      </nav>

      <div className="cx-main">
        <header className="cx-head">
          {!side && (
            <button className="cx-ib" onClick={toggleSide} title="Show chats" aria-label="Show chats">
              {Ico.side}
            </button>
          )}
          {!side && (
            <button className="cx-ib" onClick={add} title="New chat (Ctrl+Shift+O)" aria-label="New chat">
              {Ico.plus}
            </button>
          )}
          {chat && renaming === `head:${chat.id}` ? (
            nameBox(chat, "cx-rn-head")
          ) : (
            <button
              className="cx-title"
              onClick={() => chat && msgs.length && setRenaming(`head:${chat.id}`)}
              title="Rename this chat"
            >
              {msgs.length ? chat?.title : "New chat"}
            </button>
          )}
          {(chat?.agent_session || chat?.from_session) && (
            <span className="cx-src" title="Also in Hermes">
              hermes
            </span>
          )}
          <span className="sp" />
          {msgs.length > 0 && (
            <span
              className="cx-ctx"
              title={`About ${used.toLocaleString()} of ${max ? max.toLocaleString() : "?"} tokens of context used`}
            >
              <Ring v={used} max={max} />
              {k(used)}
            </span>
          )}
          {prefs.chatStats && (
            <div className="cx-popw">
              <button
                className={`cx-pill ${s?.state || "off"}`}
                onClick={() => setPop(!pop)}
                aria-expanded={pop}
                title="Model status, speed and GPU"
              >
                <span
                  className={`dot ${!s || s.state === "off" ? "bad" : ["generating", "reading", "loading"].includes(s.state) ? "busy" : "ok"}`}
                />
                {s && s.state !== "off"
                  ? STATE[s.state] || s.state
                  : llm?.state === "loading"
                    ? "Starting…"
                    : "Model off"}
                {speed != null && s?.state !== "off" && <b>{speed} tok/s</b>}
              </button>
              {pop && (
                <>
                  <div className="cx-popveil" onClick={() => setPop(false)} />
                  <div className="cx-pop">
                    <ModelStats
                      s={s}
                      llm={llm}
                      onStart={() => llmDo("start")}
                      onStop={() => llmDo("stop")}
                      busyStart={busyStart}
                    />
                  </div>
                </>
              )}
            </div>
          )}
        </header>

        <div className="cx-thread" ref={thread} onScroll={onScroll}>
          <div className="cx-col">
            {!msgs.length && (
              <div className="cx-empty">
                <div className="cx-hello">
                  {ready ? `What's on your mind${name ? `, ${name}` : ""}?` : "The model is off"}
                </div>
                <div className="cx-sub">{ready ? modeInfo[3] : "Start it to chat. Hermes runs on your own GPU."}</div>
                {!ready && llm?.can_start && (
                  <button
                    className="btn acc"
                    onClick={() => llmDo("start")}
                    disabled={busyStart || llm?.state === "loading"}
                  >
                    {busyStart || llm?.state === "loading" ? (
                      <>
                        <span className="spin" /> Starting…
                      </>
                    ) : (
                      "▶ Start the model"
                    )}
                  </button>
                )}
                {ready && (
                  <div className="cx-sugg">
                    {SUGGEST[mode].map(([ic, t]) => (
                      <button key={t} onClick={() => run([], t)}>
                        <span>{ic}</span>
                        {t}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
            {msgs.map((m, i) => (
              <div key={i} className={`cx-msg ${m.role === "user" ? "u" : "a"} ${m.note ? "note" : ""}`}>
                {m.role !== "user" && (
                  <div className="cx-av" title={MODES.find(([x]) => x === (m.mode || "chat"))?.[1]}>
                    {m.mode === "code" ? "C" : "H"}
                  </div>
                )}
                <div className="cx-body">
                  {editing === i ? (
                    <Editor
                      value={m.role === "user" ? m.content : textOf(m)}
                      saveLabel={m.role === "user" ? "Save & resend" : "Save"}
                      onCancel={() => setEditing(null)}
                      onSave={(v) => (m.role === "user" ? editUser(i, v) : editReply(i, v))}
                    />
                  ) : m.role === "user" ? (
                    <UserText text={m.content} />
                  ) : (
                    <>
                      {m.content != null && <Markdown text={m.content} />}
                      {blocks(m.steps).map((st, j, all) =>
                        st.kind === "tools" ? (
                          <ToolGroup key={j} tools={st.tools} decide={decide} live={m.live && j === all.length - 1} />
                        ) : st.kind === "tool" ? (
                          <ToolCard key={j} t={st} decide={decide} />
                        ) : st.kind === "note" ? (
                          <div key={j} className={`mc-note ${st.cls}`}>
                            {st.text}
                            {st.cls === "down" && i === lastA && !busy && (
                              <button className="link" onClick={() => regenerate(i)}>
                                Try again
                              </button>
                            )}
                          </div>
                        ) : (
                          <div key={j}>
                            {st.think && <Think text={st.think} live={m.live && !st.text && j === all.length - 1} />}
                            {st.text && <Markdown text={st.text} />}
                          </div>
                        ),
                      )}
                      {m.live && !(m.steps || []).length && (
                        <div className="cx-typing">
                          <i />
                          <i />
                          <i />
                        </div>
                      )}
                    </>
                  )}
                  {!m.live && editing !== i && !m.note && (
                    <div className={`cx-acts2 ${i === lastA ? "last" : ""}`}>
                      <Copy text={m.role === "user" ? m.content : textOf(m)} />
                      <button onClick={() => setEditing(i)} disabled={busy}>
                        Edit
                      </button>
                      {m.role === "assistant" && (
                        <button onClick={() => regenerate(i)} disabled={busy}>
                          Retry
                        </button>
                      )}
                      <button onClick={() => remove(i)} disabled={busy}>
                        Delete
                      </button>
                      {m.role === "assistant" && m.stats && (
                        <span className="cx-meta">
                          {m.stats.tok_s ?? "—"} tok/s · {m.stats.tokens} tok
                        </span>
                      )}
                    </div>
                  )}
                </div>
              </div>
            ))}
            {err && <div className="cx-err down">{err}</div>}
          </div>
        </div>

        <div className="cx-foot">
          {!atEnd && msgs.length > 0 && (
            <button className="cx-end" onClick={toEnd} aria-label="Jump to latest">
              {Ico.down}
            </button>
          )}
          <form className="cx-in" onSubmit={send}>
            <textarea
              ref={box}
              rows={1}
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder={
                ready
                  ? `Message ${modeInfo[1] === "Chat" ? "Hermes" : modeInfo[1]}…`
                  : "Type now; start the model to send"
              }
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey && !touch) send(e);
                else if (e.key === "ArrowUp" && !text && !busy) {
                  // Up in an empty box edits your last message
                  const li = msgs
                    .map((m, j) => [m, j])
                    .filter(([m]) => m.role === "user")
                    .at(-1)?.[1];
                  if (li != null) {
                    e.preventDefault();
                    setEditing(li);
                  }
                }
              }}
            />
            <div className="cx-bar">
              <div className="cx-modes" role="radiogroup" aria-label="Mode">
                {MODES.map(([x, l, tip]) => (
                  <button
                    type="button"
                    key={x}
                    role="radio"
                    aria-checked={mode === x}
                    className={mode === x ? "on" : ""}
                    title={tip}
                    disabled={busy}
                    onClick={() => pickMode(x)}
                  >
                    <span className="l">{l}</span>
                  </button>
                ))}
              </div>
              {mode === "code" && chat && (
                <input
                  key={chat.id + codeDir}
                  className="cx-dir"
                  defaultValue={chat.cwd || codeDir}
                  disabled={busy}
                  spellCheck={false}
                  aria-label="Code folder"
                  title="Folder OpenCode works in, for this chat"
                  onBlur={(e) => {
                    const v = e.target.value.trim();
                    if (v !== (chat.cwd || codeDir)) patch(chat.id, (c) => ({ ...c, cwd: v || undefined }));
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      e.target.blur();
                    }
                  }}
                />
              )}
              <span className="sp" />
              {!ready && !busy && llm?.can_start && (
                <button
                  type="button"
                  className="btn sm"
                  onClick={() => llmDo("start")}
                  disabled={busyStart || llm?.state === "loading"}
                >
                  {busyStart || llm?.state === "loading" ? "Starting…" : "Start model"}
                </button>
              )}
              {busy ? (
                <button type="button" className="cx-send stop" onClick={stop} title="Stop (Esc)" aria-label="Stop">
                  {Ico.stop}
                </button>
              ) : (
                <button className="cx-send" disabled={!text.trim() || !ready} title="Send (Enter)" aria-label="Send">
                  {Ico.up}
                </button>
              )}
            </div>
          </form>
          <div className="cx-hint">
            {touch ? "" : "Enter to send · Shift+Enter new line · ↑ edit last · / focus · Esc stop"}
          </div>
        </div>
      </div>
    </section>
  );
}
