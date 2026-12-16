"use client";
// Markets: the heatmap first, then the research studio (type a ticker or topic and it all gathers), your money
// (portfolio, lists, journal), the tools (options thesis, signal lab) and the feeds (news, events, moves, filings, ideas).
import { useEffect, useState } from "react";
import { api } from "../shared/api";
import Holdings from "./Holdings";
import Lists from "./Lists";
import Heatmap from "../heatmap/Heatmap";
import Desk from "./Desk";
import Journal from "./Journal";
import Thesis from "./Thesis";
import Signals from "./Signals";
import Studio from "./Studio";
import { JumpBar, Peek } from "../shared/ui";
import { usePrefs } from "../shared/prefs";

const JUMP = [
  ["Heatmap", ".hm"],
  ["Research", ".studio"],
  ["Portfolio", ".pf"],
  ["Journal", ".jr"],
  ["Options", ".th"],
  ["Signals", ".sg"],
  ["Feeds", ".rdesk"],
  ["Ideas", ".ti"],
];

export default function Markets() {
  const { prefs } = usePrefs();
  const show = (k) => !prefs.mktHidden.includes(k);
  const [S, setS] = useState(null);
  const [uni, setUni] = useState([]);
  const load = () =>
    api("/api/snapshot")
      .then(setS)
      .catch(() => {});
  useEffect(() => {
    load();
    api("/api/invest/status")
      .then((d) => setUni(d.universe || []))
      .catch(() => {});
    const t = setInterval(load, 60000);
    return () => clearInterval(t);
  }, []);

  return (
    <div className="mkt-page">
      <JumpBar items={JUMP} />
      {show("heatmap") && <Heatmap />}
      {show("studio") && <Studio universe={uni} />}
      {show("portfolio") && (
        <div className="mkt-top">
          <Peek max={520}>
            <Holdings />
          </Peek>
          <Peek>
            {S ? (
              <Lists S={S} reload={load} />
            ) : (
              <section className="card">
                <div className="skel" style={{ height: 220 }} />
              </section>
            )}
          </Peek>
        </div>
      )}
      {show("journal") && (
        <Peek>
          <Journal />
        </Peek>
      )}
      {(show("thesis") || show("signals")) && (
        <div className="mkt-lab">
          {show("thesis") && (
            <Peek>
              <Thesis />
            </Peek>
          )}
          {show("signals") && (
            <Peek>
              <Signals />
            </Peek>
          )}
        </div>
      )}
      {show("desk") && <Desk />}
    </div>
  );
}
