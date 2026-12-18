// Quick add: reads a date, a time and a "!" off the END of what you typed ("Essay draft fri 5pm !").
// Only the end counts, so a word like "Sun" in the middle of a title is left alone.
const DAYS = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];
const MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];
const pad = (n) => String(n).padStart(2, "0");
const ymd = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const plus = (now, n) => new Date(now.getFullYear(), now.getMonth(), now.getDate() + n);

/** month is 0-11; a date already gone by means next year. null when it isn't a real date (Feb 31). */
function monthDay(now, month, day) {
  let d = new Date(now.getFullYear(), month, day);
  if (d < plus(now, 0)) d = new Date(now.getFullYear() + 1, month, day);
  return d.getMonth() === month && d.getDate() === day ? d : null;
}

// [pattern at the end of the text, (match, now) => Date | null]
const DATES = [
  [/(?:today|tonight)$/i, (m, now) => plus(now, 0)],
  [/(?:tomorrow|tmrw|tmr)$/i, (m, now) => plus(now, 1)],
  [/in (\d{1,3}) (day|week)s?$/i, (m, now) => plus(now, m[1] * (/week/i.test(m[2]) ? 7 : 1))],
  [
    /(next )?(sun|mon|tues?|wed|thur?s?|fri|sat|sunday|monday|tuesday|wednesday|thursday|friday|saturday)$/i,
    (m, now) => {
      const to = DAYS.findIndex((d) => d.startsWith(m[2].toLowerCase().slice(0, 3)));
      return plus(now, ((to - now.getDay() + 7) % 7 || 7) + (m[1] && (to - now.getDay() + 7) % 7 ? 7 : 0));
    },
  ],
  [
    /(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* (\d{1,2})(?:st|nd|rd|th)?$/i,
    (m, now) => monthDay(now, MONTHS.indexOf(m[1].toLowerCase()), +m[2]),
  ],
  [/(\d{1,2})\/(\d{1,2})$/, (m, now) => (m[1] >= 1 && m[1] <= 12 ? monthDay(now, m[1] - 1, +m[2]) : null)],
];

function readTime(text) {
  let m = text.match(/(\d{1,2})(?::(\d{2}))? ?(am|pm)$/i);
  if (m && m[1] >= 1 && m[1] <= 12 && (m[2] || 0) < 60)
    return [m, `${pad((m[1] % 12) + (/pm/i.test(m[3]) ? 12 : 0))}:${m[2] || "00"}`];
  m = text.match(/(\d{1,2}):(\d{2})$/);
  if (m && m[1] < 24 && m[2] < 60) return [m, `${pad(m[1])}:${m[2]}`];
  m = text.match(/(noon|midnight)$/i);
  return m ? [m, /noon/i.test(m[1]) ? "12:00" : "23:59"] : null;
}

/** "Essay draft fri 5pm !" -> {title: "Essay draft", due: "2026-12-18T17:00", high: true}. due is null when there's no date. */
export function parseQuick(input, now = new Date()) {
  let text = input.trim().replace(/\s+/g, " ");
  let day = null,
    time = null,
    high = false;
  const cut = (m) =>
    (text = text
      .slice(0, m.index)
      .replace(/(?:\s(?:by|due|on|at|@))+\s*$/i, "")
      .trim());
  const alone = (m) => m.index > 0 && text[m.index - 1] === " "; // a whole word, with a title left in front of it
  for (let go = true; go;) {
    go = false;
    const bang = text.match(/!+$/);
    if (!high && bang && alone(bang)) {
      high = go = true;
      cut(bang);
      continue;
    }
    const t = !time && readTime(text);
    if (t && alone(t[0])) {
      time = t[1];
      go = true;
      cut(t[0]);
      continue;
    }
    if (day) continue;
    for (const [re, get] of DATES) {
      const m = text.match(re);
      const d = m && alone(m) && get(m, now);
      if (!d) continue;
      if (!time && /tonight$/i.test(m[0])) time = "21:00";
      day = d;
      go = true;
      cut(m);
      break;
    }
  }
  if (time && !day) day = plus(now, time > `${pad(now.getHours())}:${pad(now.getMinutes())}` ? 0 : 1);
  return { title: text, due: day ? ymd(day) + (time ? `T${time}` : "") : null, high };
}
