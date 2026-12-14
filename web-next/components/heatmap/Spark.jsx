"use client";
// Tiny sparkline of recent closes, drawn inside a heatmap tile.

/** Tiny closing-price line, green if it ended higher than it started. */
export default function Spark({ data, height = 32 }) {
  const pts = (data || []).filter((v) => v != null);
  if (pts.length < 2) return null;
  const W = 100, min = Math.min(...pts), max = Math.max(...pts), span = max - min || 1;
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
