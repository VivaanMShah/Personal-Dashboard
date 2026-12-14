"use client";
// Phone helpers. usePhone(): true on narrow screens (≤760px, same breakpoint as the phone CSS).
// <Peek>: on a phone, a long card shows its first ~max px with a fade and "Show all" (like an app widget), so Today and
// Markets read as a short stack of previews instead of a dozen screens of scrolling. On desktop it renders children as-is.
import { useEffect, useRef, useState } from "react";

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

export default function Peek({ children, max = 440 }) {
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
      <div ref={inner} className="peek-in" style={capped ? { maxHeight: max } : undefined}>{children}</div>
      {tall && <button className="peek-btn" onClick={toggle}>{open ? "Show less" : "Show all"}</button>}
    </div>
  );
}
