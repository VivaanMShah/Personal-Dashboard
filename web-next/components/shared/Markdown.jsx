"use client";
// Small, safe Markdown for model replies: paragraphs, lists, headings, code blocks (with Copy), tables, quotes, rules,
// `code`, **bold**, *italic* and [links](https://...). Builds React elements, never raw HTML.
import { useState } from "react";

const INLINE =
  /(`[^`\n]+`|\*\*[^*\n]+\*\*|__[^_\n]+__|\[[^\]\n]+\]\(https?:\/\/[^)\s]+\)|https?:\/\/[^\s)<>]+[^\s)<>.,;:!?'"]|\*[^*\s][^*\n]*\*|_[^_\s][^_\n]*_)/g;

function inline(text, key = "") {
  return String(text)
    .split(INLINE)
    .map((part, i) => {
      const k = `${key}-${i}`;
      if (i % 2 === 0) return part;
      if (part.startsWith("`")) return <code key={k}>{part.slice(1, -1)}</code>;
      if (part.startsWith("**") || part.startsWith("__")) return <b key={k}>{inline(part.slice(2, -2), k)}</b>;
      if (part.startsWith("[")) {
        const m = /^\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)$/.exec(part);
        return m ? (
          <a key={k} href={m[2]} target="_blank" rel="noreferrer">
            {m[1]}
          </a>
        ) : (
          part
        );
      }
      if (part.startsWith("http"))
        return (
          <a key={k} href={part} target="_blank" rel="noreferrer">
            {part.replace(/^https?:\/\/(www\.)?/, "").slice(0, 60)}
          </a>
        );
      return <i key={k}>{part.slice(1, -1)}</i>;
    });
}

const LIST = /^\s*([-*•]|\d+[.)])\s+/;
const row = (l) =>
  l
    .trim()
    .replace(/^\||\|$/g, "")
    .split("|")
    .map((c) => c.trim());

function blocks(text) {
  const out = [];
  const lines = String(text || "")
    .replace(/\r/g, "")
    .split("\n");
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (/^```/.test(line)) {
      const lang = line.slice(3).trim();
      const body = [];
      i++;
      while (i < lines.length && !/^```/.test(lines[i])) body.push(lines[i++]);
      i++;
      out.push({ t: "code", lang, body: body.join("\n") });
    } else if (/^\s*\|.*\|\s*$/.test(line) && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1] || "")) {
      const head = row(line);
      i += 2;
      const rows = [];
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) rows.push(row(lines[i++]));
      out.push({ t: "table", head, rows });
    } else if (/^\s*>/.test(line)) {
      const body = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) body.push(lines[i++].replace(/^\s*>\s?/, ""));
      out.push({ t: "quote", body: body.join("\n") });
    } else if (/^\s*([-*_])\s*\1\s*\1[\s\1]*$/.test(line)) {
      out.push({ t: "hr" });
      i++;
    } else if (LIST.test(line)) {
      const ordered = /^\s*\d+[.)]\s+/.test(line);
      const items = [];
      while (i < lines.length && LIST.test(lines[i])) items.push(lines[i++].replace(LIST, ""));
      out.push({ t: ordered ? "ol" : "ul", items });
    } else if (/^#{1,6}\s+/.test(line)) {
      out.push({ t: "h", body: line.replace(/^#{1,6}\s+/, "") });
      i++;
    } else if (!line.trim()) {
      i++;
    } else {
      const para = [];
      while (i < lines.length && lines[i].trim() && !/^```|^\s*>|^#{1,6}\s+/.test(lines[i]) && !LIST.test(lines[i]))
        para.push(lines[i++]);
      out.push({ t: "p", body: para.join("\n") });
    }
  }
  return out;
}

function Code({ lang, body }) {
  const [ok, setOk] = useState(false);
  return (
    <div className="md-code">
      <div className="md-code-h">
        <span>{lang || "code"}</span>
        <button
          onClick={() => {
            navigator.clipboard?.writeText(body);
            setOk(true);
            setTimeout(() => setOk(false), 1200);
          }}
        >
          {ok ? "Copied" : "Copy"}
        </button>
      </div>
      <pre>
        <code>{body}</code>
      </pre>
    </div>
  );
}

export default function Markdown({ text }) {
  return (
    <div className="md">
      {blocks(text).map((b, n) => {
        if (b.t === "code") return <Code key={n} lang={b.lang} body={b.body} />;
        if (b.t === "h") return <h4 key={n}>{inline(b.body, n)}</h4>;
        if (b.t === "hr") return <hr key={n} />;
        if (b.t === "quote") return <blockquote key={n}>{inline(b.body, n)}</blockquote>;
        if (b.t === "table")
          return (
            <div key={n} className="md-table">
              <table>
                <thead>
                  <tr>
                    {b.head.map((c, j) => (
                      <th key={j}>{inline(c, `${n}h${j}`)}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {b.rows.map((r, j) => (
                    <tr key={j}>
                      {r.map((c, x) => (
                        <td key={x}>{inline(c, `${n}.${j}.${x}`)}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        if (b.t === "ul" || b.t === "ol") {
          const L = b.t;
          return (
            <L key={n}>
              {b.items.map((it, j) => (
                <li key={j}>{inline(it, `${n}.${j}`)}</li>
              ))}
            </L>
          );
        }
        return (
          <p key={n}>
            {b.body
              .split("\n")
              .flatMap((ln, j) =>
                j ? [<br key={`br${j}`} />, ...[].concat(inline(ln, `${n}.${j}`))] : [].concat(inline(ln, `${n}.${j}`)),
              )}
          </p>
        );
      })}
    </div>
  );
}
