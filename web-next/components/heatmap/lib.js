// Heatmap helpers: default settings, number formatting and the treemap layout.

export const HM_DEFAULTS = {
  list: "__all__",
  metric: "1d",
  group: "sector",
  size: "activity",
  range: "6M",
  indicators: null,
};

export const fmtPct = (v) => (v == null ? "—" : `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`);
export const fmtNum = (v, d = 2) =>
  v == null
    ? "—"
    : v.toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: Math.abs(v) < 1000 ? d : 0 });
export const fmtVol = (v) =>
  !v
    ? "—"
    : v >= 1e9
      ? `${(v / 1e9).toFixed(2)}B`
      : v >= 1e6
        ? `${(v / 1e6).toFixed(1)}M`
        : v >= 1e3
          ? `${(v / 1e3).toFixed(0)}K`
          : String(v);

// Squarified treemap (Bruls, Huizing, van Wijk). Keeps tiles close to square so labels fit.

function worst(row, side, sum) {
  let max = -Infinity,
    min = Infinity;
  for (const r of row) {
    if (r.area > max) max = r.area;
    if (r.area < min) min = r.area;
  }
  const s2 = sum * sum,
    side2 = side * side;
  return Math.max((side2 * max) / s2, s2 / (side2 * min));
}

/** items: [{value, ...}] -> [{...item, x, y, w, h}] filling rect {x, y, w, h}. */
export function squarify(items, rect) {
  const total = items.reduce((s, i) => s + (i.value > 0 ? i.value : 0), 0);
  if (!total || rect.w <= 0 || rect.h <= 0) return [];
  const scale = (rect.w * rect.h) / total;
  const nodes = items
    .filter((i) => i.value > 0)
    .sort((a, b) => b.value - a.value)
    .map((item) => ({ item, area: item.value * scale }));
  const out = [];
  let { x, y, w, h } = rect;
  let row = [],
    rowSum = 0;

  const place = () => {
    if (w >= h) {
      // strip down the left side
      const cw = rowSum / h;
      let cy = y;
      for (const n of row) {
        const ch = n.area / cw;
        out.push({ ...n.item, x, y: cy, w: cw, h: ch });
        cy += ch;
      }
      x += cw;
      w -= cw;
    } else {
      // strip across the top
      const ch = rowSum / w;
      let cx = x;
      for (const n of row) {
        const cw = n.area / ch;
        out.push({ ...n.item, x: cx, y, w: cw, h: ch });
        cx += cw;
      }
      y += ch;
      h -= ch;
    }
    row = [];
    rowSum = 0;
  };

  for (const n of nodes) {
    if (!row.length) {
      row.push(n);
      rowSum = n.area;
      continue;
    }
    const side = Math.min(w, h);
    if (worst([...row, n], side, rowSum + n.area) <= worst(row, side, rowSum)) {
      row.push(n);
      rowSum += n.area;
    } else {
      place();
      row.push(n);
      rowSum = n.area;
    }
  }
  if (row.length) place();
  return out;
}

/**
 * Two levels: groups, then tiles inside each group (with a header strip when there's room).
 * groups: [{name, tiles: [{value, ...}]}] -> {groups: [{name, x, y, w, h, header}], tiles: [{..., x, y, w, h, group}]}
 */
export function layoutGroups(groups, width, height, { gap = 3, header = 22 } = {}) {
  const outer = squarify(
    groups.map((g) => ({ ...g, value: g.tiles.reduce((s, t) => s + t.value, 0) })),
    { x: 0, y: 0, w: width, h: height },
  );
  const tiles = [];
  const boxes = outer.map((g) => {
    const box = { name: g.name, x: g.x + gap / 2, y: g.y + gap / 2, w: g.w - gap, h: g.h - gap };
    box.header = box.h > header * 2.4 && box.w > 70; // only label groups that can afford it
    const inner = { x: box.x, y: box.y + (box.header ? header : 0), w: box.w, h: box.h - (box.header ? header : 0) };
    for (const t of squarify(g.tiles, inner)) {
      tiles.push({ ...t, group: g.name, x: t.x + 1, y: t.y + 1, w: Math.max(0, t.w - 2), h: Math.max(0, t.h - 2) });
    }
    return box;
  });
  return { groups: boxes, tiles };
}
