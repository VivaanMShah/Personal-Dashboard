"use client";
import { useEffect, useState } from "react";
import Today from "@/components/today/Today";
import ChatTab from "@/components/chat/ChatTab";
import Customize from "@/components/shared/Customize";
import Brain from "@/components/shared/Brain";
import Power from "@/components/shared/Power";
import Settings from "@/components/settings/Settings";
import Markets from "@/components/markets/Markets";
import { PrefsProvider, TABS as ALL_TABS, usePrefs } from "@/components/shared/prefs";
import { useName } from "@/components/shared/ui";
// Markets keeps the key "heatmap" so old #heatmap?t=NVDA links keep working

// Tab icons for the phone's bottom bar (desktop shows the labels only).
const ICON = {
  today: (
    <svg viewBox="0 0 24 24">
      <rect x="4" y="5" width="16" height="15" rx="3" />
      <path d="M8 3v4M16 3v4M4 10h16" />
    </svg>
  ),
  heatmap: (
    <svg viewBox="0 0 24 24">
      <path d="M4 19V9M10 19V5M16 19v-7M22 19H2" />
    </svg>
  ),
  chat: (
    <svg viewBox="0 0 24 24">
      <path d="M5 18l-1 3 4-2h9a3 3 0 0 0 3-3V7a3 3 0 0 0-3-3H7a3 3 0 0 0-3 3v8a3 3 0 0 0 1 2.2" />
    </svg>
  ),
};

/** Greeting + date + live clock. Ticks on its own so the rest of the page doesn't re-render every second. */
function Header({ tabs, onCustomize, onSearch }) {
  const { prefs } = usePrefs();
  const [now, setNow] = useState(null);
  const name = useName();
  useEffect(() => {
    setNow(new Date());
    const t = setInterval(() => setNow(new Date()), prefs.seconds ? 1000 : 15000);
    return () => clearInterval(t);
  }, [prefs.seconds]);
  const h = now?.getHours() ?? 12;
  const greet = h < 4 ? "Up late" : h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
  return (
    <header className="top">
      <span className="logo">{(name || "D")[0].toUpperCase()}</span>
      <div>
        <div className="hi">
          {greet}
          {name ? (
            <>
              , <em>{name}</em>
            </>
          ) : null}
        </div>
        <div className="date">
          <span className="d-long">
            {now?.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric", year: "numeric" })}
          </span>
          <span className="d-short">
            {now?.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })}
          </span>
          {now && (
            <>
              <span>·</span>
              <span className="clock">
                {now.toLocaleTimeString([], {
                  hour: "numeric",
                  minute: "2-digit",
                  ...(prefs.seconds ? { second: "2-digit" } : {}),
                })}
              </span>
            </>
          )}
        </div>
      </div>
      <span className="sp" />
      {tabs}
      <Power />
      <button className="gear" onClick={onSearch} title="Search everything (Ctrl+K)" aria-label="Search everything">
        <svg
          width="18"
          height="18"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
        >
          <circle cx="11" cy="11" r="6" />
          <path d="M20 20l-4.5-4.5" />
        </svg>
      </button>
      <button className="gear" onClick={onCustomize} title="Customize" aria-label="Customize">
        <svg
          width="18"
          height="18"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
        >
          <path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0" />
          <circle cx="16" cy="6" r="2" />
          <circle cx="10" cy="12" r="2" />
          <circle cx="18" cy="18" r="2" />
        </svg>
      </button>
    </header>
  );
}

function App() {
  // null until the URL hash is read, so opening #heatmap never mounts Today (and its model calls) first
  const { prefs } = usePrefs();
  const TABS = ALL_TABS.filter(([k]) => prefs.tabs.includes(k));
  const [tab, setTab] = useState(null);
  const [cust, setCust] = useState(false);
  const [brain, setBrain] = useState(false);
  useEffect(() => {
    const k = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setBrain((b) => !b);
      }
    };
    addEventListener("keydown", k);
    return () => removeEventListener("keydown", k);
  }, []);

  useEffect(() => {
    const sync = () => {
      const saved = window.location.hash.slice(1).split("?")[0]; // "#heatmap?t=NVDA" -> heatmap
      setTab(saved === "settings" || ALL_TABS.some(([k]) => k === saved) ? saved : (t) => t || prefs.startTab);
    };
    sync();
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, [prefs.startTab]);

  const go = (k) => {
    if (k === tab) return window.scrollTo({ top: 0, behavior: "smooth" }); // tapping the open tab goes back to the top, like an app
    navigator.vibrate?.(8); // a light tick on Android; iPhones ignore it
    setTab(k);
    history.replaceState(null, "", "#" + k);
    window.scrollTo(0, 0);
  };
  const tabs = (cls) => (
    <nav className={`tabs ${cls}`}>
      {TABS.map(([k, l]) => (
        <button
          key={k}
          className={`tab ${tab === k ? "on" : ""}`}
          onClick={() => go(k)}
          aria-current={tab === k ? "page" : undefined}
        >
          <span className="tab-i" aria-hidden="true">
            {ICON[k]}
          </span>
          <span className="tab-l">{l}</span>
        </button>
      ))}
    </nav>
  );

  return (
    <div className="shell" data-tab={tab || ""}>
      <Header tabs={tabs("desk")} onCustomize={() => setCust(true)} onSearch={() => setBrain(true)} />
      {tab === "today" && <Today />}
      {tab === "heatmap" && <Markets />}
      {/* Chat stays mounted too, so a reply keeps streaming while you look elsewhere */}
      <div style={{ display: tab === "chat" ? "block" : "none" }}>
        <ChatTab />
      </div>
      {tab === "settings" && <Settings onCustomize={() => setCust(true)} />}
      <div className="bottom">{tabs("")}</div>
      <Customize
        open={cust}
        onClose={() => setCust(false)}
        onSettings={() => {
          setCust(false);
          go("settings");
        }}
      />
      <Brain open={brain} onClose={() => setBrain(false)} />
    </div>
  );
}

export default function Page() {
  return (
    <PrefsProvider>
      <App />
    </PrefsProvider>
  );
}
