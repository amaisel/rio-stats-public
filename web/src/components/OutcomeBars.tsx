import type { Rates } from "../api";
import { pct } from "../format";

export interface OutcomeRow extends Rates {
  name: string;
  /** Highlight the row (the launch window). */
  window?: boolean;
}

/** One bar per group, as long as its hit rate and split into singles, doubles and
 *  triples, and homers (the spray chart's colors); the pale track is outs. */
export function OutcomeBars({ rows, total, label }: { rows: OutcomeRow[]; total?: number; label: string }) {
  const shown = rows.filter((r) => r.n > 0);
  if (!shown.length) return <p className="muted">No balls in play here yet.</p>;
  return (
    <ul className="obars" aria-label={label}>
      {shown.map((r) => {
        const o = r.outcomes ?? { "1B": 0, "2B": 0, "3B": 0, HR: 0 };
        const parts = [
          { key: "1B", n: o["1B"], color: "var(--you)", word: "singles" },
          { key: "xbh", n: o["2B"] + o["3B"], color: "var(--opp)", word: "doubles or triples" },
          { key: "HR", n: o.HR, color: "var(--s3)", word: "homers" },
        ];
        const desc = `${r.name}: ${r.n} balls, ${pct(r.hit_rate)} hits (` +
          parts.map((p) => `${p.n} ${p.word}`).join(", ") + ")";
        return (
          <li key={r.name} className={`obar${r.window ? " window" : ""}`} aria-label={desc} title={desc}>
            <div className="obar-name">
              {r.name}
              <span className="obar-n">{r.n} ball{r.n === 1 ? "" : "s"}{total ? ` · ${pct(r.n / total)}` : ""}</span>
            </div>
            <div className="obar-track" aria-hidden="true">
              {parts.map((p) => p.n > 0 && <i key={p.key} style={{ width: `${(p.n / r.n) * 100}%`, background: p.color }} />)}
            </div>
            <div className="obar-val">{pct(r.hit_rate)}</div>
          </li>
        );
      })}
    </ul>
  );
}
