"use client";
// Customize drawer: look (style, theme, accent, font, corners, density), tabs, Today cards, Markets sections, Chat. Saved via prefs.jsx.
import SelfEdit from "./SelfEdit";
import { useEffect, useState } from "react";
import { ACCENTS, CARDS, DEFAULTS, FONTS, MKT, RADII, STYLES, TABS, usePrefs } from "./prefs";

function Seg({ value, options, onChange }) {
  return (
    <div className="seg">
      {options.map(([k, l]) => (
        <button key={k} className={value === k ? "on" : ""} onClick={() => onChange(k)}>
          {l}
        </button>
      ))}
    </div>
  );
}

function Switch({ on, onChange, label }) {
  return (
    <button className={`tog ${on ? "on" : ""}`} onClick={() => onChange(!on)} aria-pressed={on}>
      <i />
      {label}
    </button>
  );
}

const SECTIONS = [
  ["look", "Look"],
  ["page", "Page"],
  ["cards", "Cards"],
  ["change", "Change it"],
];

export default function Customize({ open, onClose, onSettings }) {
  const { prefs, update } = usePrefs();
  const [sec, setSec] = useState("look");

  useEffect(() => {
    if (!open) return;
    const esc = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [open, onClose]);

  const flip = (key, k) =>
    update((p) => ({ [key]: p[key].includes(k) ? p[key].filter((x) => x !== k) : [...p[key], k] }));
  const tabOn = (k) => prefs.tabs.includes(k);
  const toggleTab = (k) =>
    update((p) => ({
      tabs: tabOn(k)
        ? p.tabs.filter((x) => x !== k)
        : TABS.map(([x]) => x).filter((x) => x === k || p.tabs.includes(x)),
    }));

  return (
    <>
      <div className={`cz-veil ${open ? "open" : ""}`} onClick={onClose} />
      <aside className={`cz ${open ? "open" : ""}`} aria-hidden={!open}>
        <div className="cz-head">
          <b>Customize</b>
          <span className="sp" />
          <button className="btn sm" onClick={onSettings}>
            Settings
          </button>
          <button className="btn sm" onClick={onClose}>
            Done
          </button>
        </div>
        <div className="cz-nav">
          <Seg value={sec} onChange={setSec} options={SECTIONS} />
        </div>
        <div className="cz-body">
          {sec === "look" && (
            <>
              <section>
                <div className="cz-sub">Style</div>
                <div className="cz-styles">
                  {STYLES.map(([k, l]) => (
                    <button
                      key={k}
                      className={`cz-style ${k} ${prefs.style === k ? "on" : ""}`}
                      onClick={() => update({ style: k })}
                    >
                      <span className="cz-prev">
                        <i />
                        <i />
                        <i />
                      </span>
                      {l}
                    </button>
                  ))}
                </div>
              </section>
              <section>
                <div className="cz-sub">Theme</div>
                <Seg
                  value={prefs.theme}
                  onChange={(v) => update({ theme: v })}
                  options={[
                    ["auto", "Auto"],
                    ["light", "Light"],
                    ["dark", "Dark"],
                  ]}
                />
              </section>
              <section>
                <div className="cz-sub">Accent</div>
                <div className="swatches">
                  {Object.entries(ACCENTS).map(([k, c]) => (
                    <button
                      key={k}
                      title={k}
                      className={`sw ${prefs.accent === k ? "on" : ""}`}
                      style={{ background: c }}
                      onClick={() => update({ accent: k })}
                    />
                  ))}
                  <label
                    className={`sw sw-custom ${prefs.accent === "custom" ? "on" : ""}`}
                    title="Pick any colour"
                    style={{ background: prefs.accentHex }}
                  >
                    <input
                      type="color"
                      value={prefs.accentHex}
                      onChange={(e) => update({ accent: "custom", accentHex: e.target.value })}
                    />
                  </label>
                </div>
              </section>
              <section>
                <div className="cz-sub">Font</div>
                <Seg
                  value={prefs.font}
                  onChange={(v) => update({ font: v })}
                  options={FONTS.map(([k, l]) => [k, k === "auto" ? "Auto" : l])}
                />
              </section>
              <section>
                <div className="cz-sub">Corners</div>
                <Seg value={prefs.radius} onChange={(v) => update({ radius: v })} options={RADII} />
              </section>
              <section>
                <div className="cz-sub">Density</div>
                <Seg
                  value={prefs.density}
                  onChange={(v) => update({ density: v })}
                  options={[
                    ["comfortable", "Comfortable"],
                    ["compact", "Compact"],
                  ]}
                />
              </section>
              <section className="cz-toggles">
                <Switch on={prefs.glow} onChange={(v) => update({ glow: v })} label="Colour wash behind the page" />
              </section>
            </>
          )}

          {sec === "page" && (
            <>
              <section>
                <div className="cz-sub">Tabs</div>
                <div className="cz-toggles">
                  {TABS.map(([k, l]) => (
                    <Switch key={k} on={tabOn(k)} onChange={() => toggleTab(k)} label={l} />
                  ))}
                </div>
              </section>
              <section>
                <div className="cz-sub">Open on</div>
                <Seg
                  value={prefs.startTab}
                  onChange={(v) => update({ startTab: v })}
                  options={TABS.filter(([k]) => tabOn(k))}
                />
              </section>
              <section>
                <div className="cz-sub">Greeting name</div>
                <input
                  className="input"
                  style={{ width: "100%" }}
                  value={prefs.name}
                  maxLength={40}
                  onChange={(e) => update({ name: e.target.value })}
                />
              </section>
              <section className="cz-toggles">
                <Switch on={prefs.stats} onChange={(v) => update({ stats: v })} label="Stats row on Today" />
                <Switch
                  on={prefs.agentLayout}
                  onChange={(v) => update({ agentLayout: v })}
                  label="Let the autopilot arrange Today"
                />
                <Switch on={prefs.seconds} onChange={(v) => update({ seconds: v })} label="Clock seconds" />
              </section>
              <section>
                <div className="cz-sub">Headlines shown</div>
                <Seg
                  value={prefs.newsCount}
                  onChange={(v) => update({ newsCount: v })}
                  options={[
                    [5, "5"],
                    [10, "10"],
                    [15, "15"],
                  ]}
                />
              </section>
              <section>
                <div className="cz-sub">Chat</div>
                <div className="cz-toggles">
                  <Switch on={prefs.chatStats} onChange={(v) => update({ chatStats: v })} label="Model speed pill" />
                  <Switch on={prefs.chatWide} onChange={(v) => update({ chatWide: v })} label="Wide messages" />
                </div>
              </section>
            </>
          )}

          {sec === "cards" && (
            <>
              <section>
                <div className="cz-sub">Today</div>
                <div className="cz-toggles">
                  {prefs.widgets.map((w) => (
                    <Switch
                      key={w.id}
                      on={!prefs.hidden.includes(w.id)}
                      onChange={() => flip("hidden", w.id)}
                      label={CARDS[w.id]}
                    />
                  ))}
                </div>
                <div className="cz-hint">Drag and resize them with Edit layout on Today.</div>
              </section>
              <section>
                <div className="cz-sub">Markets</div>
                <div className="cz-toggles">
                  {Object.entries(MKT).map(([k, l]) => (
                    <Switch key={k} on={!prefs.mktHidden.includes(k)} onChange={() => flip("mktHidden", k)} label={l} />
                  ))}
                </div>
              </section>
            </>
          )}

          {sec === "change" && <SelfEdit />}

          <div className="cz-foot">
            <button
              className="btn"
              onClick={() => location.reload()}
              title="Load the latest version of the page (home-screen apps have no reload button)"
            >
              Reload app
            </button>
            <button className="btn" onClick={() => confirm("Reset layout and look to defaults?") && update(DEFAULTS)}>
              Reset
            </button>
          </div>
        </div>
      </aside>
    </>
  );
}
