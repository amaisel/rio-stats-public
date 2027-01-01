import type { CSSProperties, ReactNode } from "react";
import type { GameDetail, Side } from "../api";
import { dateTime } from "../format";

/** A score like 14–5 never breaks across lines. */
function keepScores(text: string) {
  return text.split(/(\d+–\d+)/).map((part, i) => (i % 2 ? <span key={i} className="nowrap">{part}</span> : part));
}

/** The game as a broadcast opens it: each side's score on a slab of its color, the line
 *  score as a bug across the seam, the headline in a caption bar. `children` hang off
 *  the bottom (the game's tabs, or links into it). */
export function Scoreboard({ detail, title, headline, children }: {
  detail: GameDetail;
  title?: ReactNode;
  headline?: ReactNode;
  children?: ReactNode;
}) {
  const { game, linescore } = detail;
  const innings = Math.max(game.innings_selected, linescore.away.innings.length, linescore.home.innings.length);
  const cols = Array.from({ length: innings }, (_, i) => i + 1);
  const mine = game.my_side;
  const slab = (side: Side) =>
    mine == null ? (side === "home" ? "var(--you-slab)" : "var(--opp-slab)") : side === mine ? "var(--you-slab)" : "var(--opp-slab)";
  const edge = (side: Side) =>
    mine == null ? (side === "home" ? "var(--you)" : "var(--opp)") : side === mine ? "var(--you)" : "var(--opp)";
  const winner: Side | null = game.home_score > game.away_score ? "home" : game.away_score > game.home_score ? "away" : null;

  const cell = (side: Side, inning: number) => {
    const runs = linescore[side].innings[inning - 1];
    const played = inning <= linescore[side].innings.length;
    // A home half that was never batted (walk-off or home ahead) shows as "x".
    if (!played) return <td key={inning} className="empty" aria-label="not played">·</td>;
    if (side === "home" && inning === linescore.home.innings.length && inning === game.innings_played &&
        runs === 0 && game.home_score > game.away_score && inning >= game.innings_selected) {
      return <td key={inning} className="dim">x</td>;
    }
    return <td key={inning} className={runs ? "" : "dim"}>{runs}</td>;
  };

  const status = game.quitter ? `${linescore[game.quitter].player} quit` : "Final";

  return (
    <section className={`bh${children ? " has-foot" : ""}`} aria-label="Score">
      <div className="bh-slabs">
        {(["away", "home"] as Side[]).map((side) => (
          <div key={side} className={`bh-side bh-${side}${winner && winner !== side ? " lost" : ""}`}
               style={{ "--slab": slab(side), "--edge": edge(side) } as CSSProperties}>
            <span className="bh-team">{linescore[side].player}{mine === side ? <span className="you-tag"> (you)</span> : null}</span>
            <span className="bh-runs">{linescore[side].R}</span>
          </div>
        ))}
        <div className="bh-badge"><span>{title ? <>{title}: </> : null}{status}, {game.stadium}</span></div>
      </div>

      <div className="bh-bug">
        <div className="bh-bug-in">
          <table>
            <thead>
              <tr>
                <th className="team-col" scope="col"><span className="sr-only">Team</span></th>
                {cols.map((i) => <th key={i} scope="col">{i}</th>)}
                <th scope="col">R</th>
                <th scope="col">H</th>
              </tr>
            </thead>
            <tbody>
              {(["away", "home"] as Side[]).map((side) => (
                <tr key={side}>
                  <td className="team"><span className="swatch" style={{ background: edge(side) }} />{linescore[side].player}</td>
                  {cols.map((i) => cell(side, i))}
                  <td className="total">{linescore[side].R}</td>
                  <td>{linescore[side].H}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <div className="bh-meta">{dateTime(game.date)}, {game.innings_played} of {game.innings_selected} innings</div>

      {headline && (
        <div className="bh-caption">
          <span className="bh-caption-tag">{game.result === "W" ? "Win" : game.result === "L" ? "Loss" : game.result === "T" ? "Tie" : "Recap"}</span>
          <p>{typeof headline === "string" ? keepScores(headline) : headline}</p>
        </div>
      )}
      {children && <div className="bh-foot">{children}</div>}
    </section>
  );
}
