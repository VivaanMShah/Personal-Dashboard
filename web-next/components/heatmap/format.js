// Shared heatmap settings + number formatting.

export const HM_DEFAULTS = { list: "__all__", metric: "1d", group: "sector", size: "activity", range: "6M", indicators: null };

export const fmtPct = (v) => (v == null ? "—" : `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`);
export const fmtNum = (v, d = 2) =>
  v == null ? "—" : v.toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: Math.abs(v) < 1000 ? d : 0 });
export const fmtVol = (v) =>
  !v ? "—" : v >= 1e9 ? `${(v / 1e9).toFixed(2)}B` : v >= 1e6 ? `${(v / 1e6).toFixed(1)}M` : v >= 1e3 ? `${(v / 1e3).toFixed(0)}K` : String(v);
