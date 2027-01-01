import { useState } from "react";
import { Link } from "react-router-dom";
import type { GameDetail, ScorecardCell, Side } from "../api";
import { OUTCOME_LABEL } from "../format";

const HITS = new Set(["1B", "2B", "3B", "HR"]);
const XBH = new Set(["2B", "3B", "HR"]);

function tone(cell: ScorecardCell): string {
  if (cell.outcome === "HR") return "sc-hr";
  if (XBH.has(cell.outcome)) return "sc-xbh";
  if (HITS.has(cell.outcome)) return "sc-hit";
  if (cell.outcome === "K") return "sc-k";
  return "sc-tone-out";
}

function turnLabel(n: number): string {
  const suf = n % 10 === 1 && n % 100 !== 11 ? "st" : n % 10 === 2 && n % 100 !== 12 ? "nd"
    : n % 10 === 3 && n % 100 !== 13 ? "rd" : "th";
  return `${n}${suf}`;
}

/** One row per batter, one cell per time through the order. The number is leverage. */
export function Scorecard({
  detail,
  selectedEvent,
  onSelectEvent,
}: {
  detail: GameDetail;
  selectedEvent: number | null;
  onSelectEvent: (eventNum: number) => void;
}) {
  const sides: Side[] = detail.game.my_side === "home" ? ["home", "away"] : ["away", "home"];
  const [side, setSide] = useState<Side>(sides[0]);
  const sc = detail.scorecard[side];
  const cols = Array.from({ length: sc.turns }, (_, i) => i + 1);
  return (
    <section className="panel" aria-label="Lineup scorecard">
      <div className="panel-head">
        <div>
          <h2>Lineup scorecard</h2>
          <span className="note">Each cell is a time through the order. The number is leverage: a single against an out, compared with the first pitch.</span>
        </div>
        <div className="seg" role="group" aria-label="Which lineup">
          {sides.map((s) => (
            <button key={s} type="button" aria-pressed={side === s} onClick={() => setSide(s)}>
              {detail.linescore[s].player}{detail.game.my_side === s ? " (you)" : ""}
            </button>
          ))}
        </div>
      </div>
      <div className="table-wrap">
        <table className="scorecard">
          <thead>
            <tr>
              <th scope="col">#</th>
              <th scope="col">Batter</th>
              {cols.map((t) => <th key={t} scope="col">{turnLabel(t)}</th>)}
            </tr>
          </thead>
          <tbody>
            {sc.rows.map((row) => (
              <tr key={row.roster_loc}>
                <td className="sc-slot">{row.roster_loc + 1}</td>
                <td className="sc-char">
                  <Link to={`/characters/${encodeURIComponent(row.char)}`}>{row.char}</Link>
                  {row.captain ? <span title="Captain"> ★</span> : null}
                </td>
                {cols.map((t) => {
                  const cell = row.turns[t - 1];
                  if (!cell) return <td key={t} className="sc-empty">—</td>;
                  const active = selectedEvent === cell.event_num;
                  const label = OUTCOME_LABEL[cell.outcome] ?? cell.outcome;
                  const li = cell.li != null ? ` Leverage ${cell.li.toFixed(2)}.` : "";
                  return (
                    <td key={t}>
                      <button
                        type="button"
                        className={`sc-cell ${tone(cell)}${active ? " active" : ""}`}
                        aria-pressed={active}
                        title={`${label}. ${cell.description}.${li}`}
                        onClick={() => onSelectEvent(cell.event_num)}
                      >
                        <span className="sc-out">{cell.outcome}</span>
                        {cell.li != null && (
                          <span className={`sc-li${cell.li >= 2 ? " hot" : ""}`}>{cell.li.toFixed(1)}</span>
                        )}
                        {cell.runs > 0 && <span className="sc-runs">+{cell.runs}</span>}
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
