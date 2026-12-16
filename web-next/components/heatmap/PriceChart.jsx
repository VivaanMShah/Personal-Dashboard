"use client";
// Candlestick chart with indicator overlays and panes (lightweight-charts), for the stock panel.
import { useEffect, useRef, useState } from "react";
import {
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
  LineStyle,
  createChart,
  createSeriesMarkers,
} from "lightweight-charts";

const RANGES = { "1M": 1, "3M": 3, "6M": 6, "1Y": 12, "2Y": 24 };
const SECOND = ["#f59e0b", "#94a3b8", "#22c55e"]; // 2nd/3rd/4th line of a multi-line indicator
const SAME_COLOR = new Set(["bbands", "donchian"]);

const alpha = (hex, a) =>
  /^#[0-9a-f]{6}$/i.test(hex)
    ? hex +
      Math.round(a * 255)
        .toString(16)
        .padStart(2, "0")
    : hex;

function monthsBack(last, n) {
  const d = new Date(last + "T00:00:00");
  d.setMonth(d.getMonth() - n);
  return d.toISOString().slice(0, 10);
}

/** Watches the page theme so the chart redraws in the right colours. */
function useThemeKey() {
  const [k, setK] = useState(0);
  useEffect(() => {
    const bump = () => setK((x) => x + 1);
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    mq.addEventListener("change", bump);
    const mo = new MutationObserver(bump);
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "style"] });
    return () => {
      mq.removeEventListener("change", bump);
      mo.disconnect();
    };
  }, []);
  return k;
}

export default function PriceChart({ data, range, onHover, markers, lines, compact }) {
  const ref = useRef(null);
  const chartRef = useRef(null);
  const theme = useThemeKey();
  const lower = data ? Object.entries(data.indicators).filter(([, s]) => s.pane === "lower") : [];
  const height = compact ? 300 + lower.length * 90 : 330 + 80 + lower.length * 110;

  useEffect(() => {
    const el = ref.current;
    if (!el || !data?.candles?.length) return;
    const css = getComputedStyle(document.documentElement);
    const v = (n) => css.getPropertyValue(n).trim();
    const up = v("--up"),
      down = v("--down"),
      line = v("--line"),
      dim = v("--dim"),
      faint = v("--faint");

    const chart = createChart(el, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: "transparent" },
        textColor: dim,
        fontSize: 11,
        fontFamily: "Inter, system-ui, sans-serif",
        attributionLogo: false,
        panes: { separatorColor: line, separatorHoverColor: v("--line-2"), enableResize: true },
      },
      grid: { vertLines: { color: line }, horzLines: { color: line } },
      rightPriceScale: { borderColor: line },
      timeScale: { borderColor: line, rightOffset: 3 },
      crosshair: { mode: CrosshairMode.Normal },
    });
    chartRef.current = chart;
    const quiet = { priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false };

    const candles = chart.addSeries(
      CandlestickSeries,
      {
        upColor: up,
        downColor: down,
        wickUpColor: up,
        wickDownColor: down,
        borderVisible: false,
      },
      0,
    );
    candles.setData(data.candles.map(({ time, open, high, low, close }) => ({ time, open, high, low, close })));
    // research studio: dated events on the chart (N news, F filing, E event, J your thesis, I paper idea) and price lines
    if (markers?.length) {
      const first = data.candles[0].time,
        last = data.candles[data.candles.length - 1].time;
      const days = data.candles.map((c) => c.time);
      const snap = (d) => days.find((x) => x >= d) || null; // weekends/holidays -> next trading day
      const col = { N: v("--acc"), F: v("--warn") || "#d97706", E: v("--dim"), J: v("--up"), I: v("--up") };
      const ms = markers
        .filter((m) => m.time >= first && m.time <= last)
        .map((m) => ({ ...m, time: snap(m.time) }))
        .filter((m) => m.time);
      const seen = new Set();
      createSeriesMarkers(
        candles,
        ms
          .filter((m) => !seen.has(m.time + m.kind) && seen.add(m.time + m.kind))
          .map((m) => ({
            time: m.time,
            position: m.kind === "E" ? "belowBar" : "aboveBar",
            shape: m.kind === "J" || m.kind === "I" ? "arrowUp" : "circle",
            color: col[m.kind] || dim,
            text: m.kind,
            size: 1,
          })),
      );
    }
    for (const l of lines || []) {
      candles.createPriceLine({
        price: l.price,
        color: l.color || faint,
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title: l.title || "",
      });
    }

    const vol = chart.addSeries(HistogramSeries, { ...quiet, priceFormat: { type: "volume" } }, 1);
    vol.setData(
      data.candles.map((c) => ({ time: c.time, value: c.volume, color: alpha(c.close >= c.open ? up : down, 0.45) })),
    );

    let pane = 2;
    for (const [key, ind] of Object.entries(data.indicators)) {
      const p = ind.pane === "overlay" ? 0 : ind.pane === "volume" ? 1 : pane++;
      let first = null;
      ind.lines.forEach((ln, i) => {
        const color = SAME_COLOR.has(key) || i === 0 ? ind.color : SECOND[(i - 1) % SECOND.length];
        let s;
        if (ln.style === "hist") {
          s = chart.addSeries(HistogramSeries, quiet, p);
          s.setData(ln.data.map((d) => ({ ...d, color: alpha(d.value >= 0 ? up : down, 0.5) })));
        } else {
          s = chart.addSeries(
            LineSeries,
            {
              ...quiet,
              color,
              lineWidth: 1.5,
              // lines drawn over the price (SMA 200, VWAP...) shouldn't stretch the axis away from the candles
              ...(p === 0 ? { autoscaleInfoProvider: () => null } : {}),
              lineStyle: ln.style === "dash" ? LineStyle.Dashed : LineStyle.Solid,
              ...(ln.style === "dots"
                ? { lineVisible: false, pointMarkersVisible: true, pointMarkersRadius: 1.5 }
                : {}),
            },
            p,
          );
          s.setData(ln.data);
        }
        first = first || s;
      });
      for (const lv of ind.levels || []) {
        first?.createPriceLine({
          price: lv,
          color: faint,
          lineWidth: 1,
          lineStyle: LineStyle.Dotted,
          axisLabelVisible: false,
        });
      }
    }

    const panes = chart.panes();
    panes[0]?.setStretchFactor(3.3);
    panes[1]?.setStretchFactor(0.8);
    for (let i = 2; i < panes.length; i++) panes[i].setStretchFactor(1.1);

    const byTime = new Map(data.candles.map((c) => [c.time, c]));
    // the chart hands times back as "YYYY-MM-DD", {year, month, day} or a UTC timestamp depending on version
    const key = (t) =>
      typeof t === "string"
        ? t
        : typeof t === "number"
          ? new Date(t * 1000).toISOString().slice(0, 10)
          : t
            ? `${t.year}-${String(t.month).padStart(2, "0")}-${String(t.day).padStart(2, "0")}`
            : null;
    chart.subscribeCrosshairMove((p) => onHover?.(byTime.get(key(p.time)) || null));

    return () => {
      chart.remove();
      chartRef.current = null;
    };
  }, [data, theme, markers, lines]);

  useEffect(() => {
    const chart = chartRef.current;
    const c = data?.candles;
    if (!chart || !c?.length) return;
    const last = c[c.length - 1].time;
    chart.timeScale().setVisibleRange({ from: monthsBack(last, RANGES[range] || 6), to: last });
  }, [range, data, theme]);

  return (
    <div className="pc">
      <div ref={ref} style={{ height }} />
    </div>
  );
}

export { RANGES };

/** Tiny closing-price line, green if it ended higher than it started. */
export function Spark({ data, height = 32 }) {
  const pts = (data || []).filter((v) => v != null);
  if (pts.length < 2) return null;
  const W = 100,
    min = Math.min(...pts),
    max = Math.max(...pts),
    span = max - min || 1;
  const xy = pts.map((v, i) => [(i / (pts.length - 1)) * W, height - 2 - ((v - min) / span) * (height - 4)]);
  const d = xy.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join("");
  const up = pts[pts.length - 1] >= pts[0];
  const color = up ? "var(--up)" : "var(--down)";
  return (
    <svg className="spark" viewBox={`0 0 ${W} ${height}`} preserveAspectRatio="none" style={{ width: "100%", height }}>
      <path d={`${d}L${W},${height}L0,${height}Z`} fill={color} opacity="0.12" />
      <path d={d} fill="none" stroke={color} strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}
