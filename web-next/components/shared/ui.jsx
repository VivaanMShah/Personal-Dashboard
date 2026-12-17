"use client";
// useName(): your name from Settings > About you.
// Phone helpers: usePhone(), <Peek> (long cards show a preview with "Show all") and <JumpBar> (section chips).
import { useEffect, useRef, useState } from "react";
import { api } from "./api";

export function usePhone() {
  const [phone, setPhone] = useState(false);
  useEffect(() => {
    const mq = window.matchMedia("(max-width: 760px)");
    const f = () => setPhone(mq.matches);
    f();
    mq.addEventListener("change", f);
    return () => mq.removeEventListener("change", f);
  }, []);
  return phone;
}

export function Peek({ children, max = 440 }) {
  const phone = usePhone();
  const inner = useRef(null);
  const box = useRef(null);
  const [tall, setTall] = useState(false);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!phone || !inner.current) return;
    const el = inner.current;
    const check = () => setTall(el.scrollHeight > max + 60);
    check();
    const ro = new ResizeObserver(check);
    [...el.children].forEach((c) => ro.observe(c));
    return () => ro.disconnect();
  }, [phone, max, children]);
  if (!phone) return children;
  const capped = tall && !open;
  const toggle = () => {
    if (open) box.current?.scrollIntoView({ block: "start", behavior: "smooth" });
    setOpen(!open);
  };
  return (
    <div ref={box} className={`peek ${capped ? "capped" : ""}`}>
      <div ref={inner} className="peek-in" style={capped ? { maxHeight: max } : undefined}>
        {children}
      </div>
      {tall && (
        <button className="peek-btn" onClick={toggle}>
          {open ? "Show less" : "Show all"}
        </button>
      )}
    </div>
  );
}

// Phone-only sticky row of section chips (hidden on desktop by CSS): tap one to scroll to that card.
// items = [[label, cssSelector], ...]. The chip for the section you're looking at is highlighted.
export function JumpBar({ items }) {
  const [on, setOn] = useState(0);
  const bar = useRef(null);
  useEffect(() => {
    const check = () => {
      let cur = 0;
      items.forEach(([, sel], i) => {
        const el = document.querySelector(sel);
        if (el && el.getBoundingClientRect().top < 140) cur = i;
      });
      setOn(cur);
    };
    check();
    window.addEventListener("scroll", check, { passive: true });
    return () => window.removeEventListener("scroll", check);
  }, [items]);
  useEffect(() => {
    // keep the highlighted chip in view
    bar.current?.children[on]?.scrollIntoView({ block: "nearest", inline: "center" });
  }, [on]);
  const go = (sel) => {
    const el = document.querySelector(sel);
    if (el) window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - 62, behavior: "smooth" });
  };
  if (items.length < 2) return null;
  return (
    <nav className="jump" ref={bar} aria-label="Jump to section">
      {items.map(([label, sel], i) => (
        <button key={sel} className={i === on ? "on" : ""} onClick={() => go(sel)}>
          {label}
        </button>
      ))}
    </nav>
  );
}

export function useName() {
  const [name, setName] = useState("");
  useEffect(() => {
    const get = () =>
      api("/api/setup")
        .then((r) => setName(r.name || ""))
        .catch(() => {});
    get();
    addEventListener("hashchange", get); // picks up a change made on the Settings page
    return () => removeEventListener("hashchange", get);
  }, []);
  return name;
}
