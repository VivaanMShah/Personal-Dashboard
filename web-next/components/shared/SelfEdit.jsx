"use client";
// Ask for a change to the dashboard itself. OpenCode builds it in a sandbox copy (agent/selfedit.py); you get a preview link and
// Apply / Reject in the Decisions card (and #alerts on Discord). Nothing changes until you tap Apply. Nothing is committed to git.
import { useEffect, useState } from "react";
import { api, rel } from "./api";

const ST = {
  building: "Building…",
  ready: "Ready: see Decisions",
  empty: "No changes made",
  failed: "Failed",
  applied: "Applied",
  rejected: "Rejected",
};

export default function SelfEdit() {
  const [list, setList] = useState([]);
  const [req, setReq] = useState("");
  const [err, setErr] = useState("");
  const [diff, setDiff] = useState(null);
  const load = () =>
    api("/api/selfedit")
      .then((d) => setList(d.proposals))
      .catch(() => {});
  const building = list.some((p) => p.status === "building");
  useEffect(() => {
    load();
    const t = setInterval(load, building ? 4000 : 30000);
    return () => clearInterval(t);
  }, [building]);

  const send = async (e) => {
    e.preventDefault();
    setErr("");
    try {
      await api("/api/selfedit", "POST", { request: req });
      setReq("");
      load();
    } catch (x) {
      setErr(x.message);
    }
  };
  const showDiff = async (p) =>
    setDiff(diff?.id === p.id ? null : { id: p.id, text: (await api(`/api/selfedit/${p.id}/diff`)).diff });

  return (
    <>
      <section>
        <div className="cz-sub">Change the dashboard</div>
        <form onSubmit={send} className="se-f">
          <textarea
            rows={3}
            value={req}
            onChange={(e) => setReq(e.target.value)}
            placeholder="e.g. Add a card on Today that shows my GPU temperature"
          />
          <button className="btn acc" disabled={building || req.trim().length < 8}>
            {building ? "Building one already…" : "Build it in a sandbox"}
          </button>
        </form>
        {err && <div className="down s">{err}</div>}
        <div className="cz-hint">
          Built by the code agent in a copy, with a preview. You approve before anything changes. The admin bot on
          Discord can ask too.
        </div>
      </section>
      {!!list.length && (
        <section>
          <div className="cz-sub">Recent</div>
          {list.slice(0, 8).map((p) => (
            <div key={p.id} className="se-row">
              <div className="s">
                <b>{p.request.slice(0, 90)}</b>
              </div>
              <div className="dim s">
                {ST[p.status] || p.status}
                {p.error ? `: ${p.error}` : ""} · {(p.changed || []).length} files
                {p.status === "ready" && p.preview_build === "ok" && (
                  <>
                    {" "}
                    ·{" "}
                    <a href={rel(`/preview/${p.id}/`)} target="_blank" rel="noreferrer">
                      preview
                    </a>
                  </>
                )}
                {!!(p.changed || []).length && (
                  <>
                    {" "}
                    ·{" "}
                    <button className="link" onClick={() => showDiff(p)}>
                      diff
                    </button>
                  </>
                )}
              </div>
              {diff?.id === p.id && <pre className="se-diff">{diff.text || "(empty)"}</pre>}
            </div>
          ))}
        </section>
      )}
    </>
  );
}
