"use client";
import { useEffect, useState } from "react";
import Today from "@/components/Today";
import Jarvis from "@/components/Jarvis";
import Log from "@/components/Log";

const TABS = [
  ["today", "Today"],
  ["jarvis", "Jarvis"],
  ["log", "Log"],
];

export default function Page() {
  const [tab, setTab] = useState("today");
  const [now, setNow] = useState(null);

  useEffect(() => {
    const saved = typeof window !== "undefined" && window.location.hash.slice(1);
    if (TABS.some(([k]) => k === saved)) setTab(saved);
    setNow(new Date());
    const t = setInterval(() => setNow(new Date()), 60000);
    return () => clearInterval(t);
  }, []);

  const go = (k) => {
    setTab(k);
    history.replaceState(null, "", "#" + k);
  };
  const h = now?.getHours() ?? 12;
  const tabs = (cls) => (
    <nav className={`tabs ${cls}`}>
      {TABS.map(([k, l]) => (
        <button key={k} className={`tab ${tab === k ? "on" : ""}`} onClick={() => go(k)}>
          {l}
        </button>
      ))}
    </nav>
  );

  return (
    <div className="shell">
      <header className="top">
        <span className="logo">J</span>
        <div>
          <div className="hi">{h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening"}, Vivaan</div>
          <div className="date">
            {now?.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}
          </div>
        </div>
        <span className="sp" />
        {tabs("desk")}
      </header>
      {tab === "today" && <Today onJarvis={() => go("jarvis")} />}
      {/* Jarvis stays mounted so a running request survives tab switches */}
      <div style={{ display: tab === "jarvis" ? "block" : "none" }}>
        <Jarvis />
      </div>
      {tab === "log" && <Log />}
      <div className="bottom">{tabs("")}</div>
    </div>
  );
}
