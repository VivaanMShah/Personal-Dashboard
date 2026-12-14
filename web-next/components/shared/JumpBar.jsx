"use client";
// Phone-only sticky row of section chips (hidden on desktop by CSS): tap one to scroll to that card.
// items = [[label, cssSelector], ...]. The chip for the section you're looking at is highlighted.
import { useEffect, useRef, useState } from "react";

export default function JumpBar({ items }) {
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
  useEffect(() => { // keep the highlighted chip in view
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
        <button key={sel} className={i === on ? "on" : ""} onClick={() => go(sel)}>{label}</button>
      ))}
    </nav>
  );
}
