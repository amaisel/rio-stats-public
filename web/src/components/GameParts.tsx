import { Link } from "react-router-dom";
import type { BoxEntry, GameDetail, Play, Side, WpaLine } from "../api";
import { halfInning, ip, num, rate, signed, wpa } from "../format";
import { OddsBadge } from "./Surprise";

export function TopPlays({ plays, mySide, selectedEvent, onSelectEvent, onWatch }: {
  plays: Play[];
  mySide: Side | null;
  selectedEvent?: number | null;
  onSelectEvent?: (eventNum: number) => void;
  onWatch?: (eventNum: number) => void;
}) {
  if (!plays.length) return <p className="muted">No plate appearances recorded.</p>;
  return (
    <ul className="plays">
      {plays.map((p) => {
        const v = mySide ? p.wpa_mine ?? 0 : p.wpa_home;
        return (
          <li key={p.event_num} className={selectedEvent === p.event_num ? "active" : undefined}>
            <span>
              {onSelectEvent
                ? <button type="button" className="link-button" onClick={() => onSelectEvent(p.event_num)}>{p.description}</button>
                : <span>{p.description}</span>}
              {p.odds?.kind && <> <OddsBadge kind={p.odds.kind} p={p.odds.p} /></>}
            </span>
            <span className="plays-end">
              {onWatch && (
                <button type="button" className="watch-btn" onClick={() => onWatch(p.event_num)} aria-label={`Watch ${p.description}`} title="Watch it in the replay">▶</button>
              )}
              <span className={`wpa ${v >= 0 ? "delta-up" : "delta-down"}`} title="Change in win probability">
                {signed(Math.round(v * 100))}%
              </span>
            </span>
          </li>
        );
      })}
    </ul>
  );
}

export function BoxScore({ detail, side }: { detail: GameDetail; side: Side }) {
  const rows = detail.box[side];
  const pitchers = rows.filter((r) => r.pitching && r.pitching.outs > 0);
  const charLink = (r: BoxEntry) => (
    <Link to={`/characters/${encodeURIComponent(r.char)}`}>{r.char}</Link>
  );
  return (
    <div className="stack" style={{ gap: 12 }}>
      <div className="table-wrap">
        <table className="stats">
          <thead>
            <tr>
              <th scope="col">Batter</th><th scope="col">AB</th><th scope="col">H</th><th scope="col">2B</th>
              <th scope="col">HR</th><th scope="col">RBI</th><th scope="col">K</th><th scope="col">AVG</th><th scope="col">wOBA</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.roster_loc}>
                <td>{charLink(r)}{r.captain ? " ★" : ""}</td>
                <td>{r.batting.AB}</td><td>{r.batting.H}</td><td>{r.batting["2B"]}</td><td>{r.batting.HR}</td>
                <td>{r.rbi}</td><td>{r.batting.K}</td><td>{rate(r.batting.AVG)}</td><td>{rate(r.batting.wOBA)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {pitchers.length > 0 && (
        <div className="table-wrap">
          <table className="stats">
            <thead>
              <tr>
                <th scope="col">Pitcher</th><th scope="col">IP</th><th scope="col">H</th><th scope="col">R</th>
                <th scope="col">ER</th><th scope="col">K</th><th scope="col">HR</th><th scope="col">Pitches</th><th scope="col">ERA</th>
              </tr>
            </thead>
            <tbody>
              {pitchers.map((r) => (
                <tr key={r.roster_loc}>
                  <td>{charLink(r)}</td><td>{ip(r.pitching!.outs)}</td><td>{r.pitching!.H}</td><td>{r.pitching!.R}</td>
                  <td>{r.pitching!.ER}</td><td>{r.pitching!.K}</td><td>{r.pitching!.HR}</td><td>{r.pitching!.pitches}</td>
                  <td>{num(r.pitching!.ERA)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function WpaTable({ title, rows, detail, count }: { title: string; rows: WpaLine[]; detail: GameDetail; count: "pa" | "bf" }) {
  const side = detail.game.my_side;
  const team = (t: Side) => (side ? (t === side ? "You" : detail.linescore[t].player) : detail.linescore[t].player);
  return (
    <div className="table-wrap">
      <table className="stats">
        <thead>
          <tr><th scope="col">{title}</th><th scope="col">Team</th><th scope="col">{count === "pa" ? "PA" : "BF"}</th><th scope="col">WPA</th></tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={`${r.team}-${r.char}`}>
              <td>
                <span className="team-dot" style={{ background: side && r.team === side ? "var(--you)" : "var(--opp)" }} aria-hidden="true" />
                <Link to={`/characters/${encodeURIComponent(r.char)}`}>{r.char}</Link>
              </td>
              <td>{team(r.team)}</td>
              <td>{r[count] ?? "—"}</td>
              <td className={r.wpa >= 0 ? "delta-up" : "delta-down"}>{wpa(r.wpa)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Who won and lost the game: batters credited with the WPA of their plate
 *  appearances, runners with their steals and pickoffs, and pitchers with minus both. */
export function WpaLeaders({ detail, top = 5 }: { detail: GameDetail; top?: number }) {
  const { batters, pitchers } = detail.wpa_leaders;
  if (!batters.length) return <p className="muted">No plate appearances recorded.</p>;
  const ends = (rows: WpaLine[]) => (rows.length <= top * 2 ? rows : [...rows.slice(0, top), ...rows.slice(-top)]);
  const side = detail.game.my_side;
  const running = detail.baserunning ?? [];
  return (
    <>
      <div className="grid grid-2" style={{ gap: 16 }}>
        <WpaTable title="Batter" rows={ends(batters)} detail={detail} count="pa" />
        <WpaTable title="Pitcher" rows={pitchers} detail={detail} count="bf" />
      </div>
      {running.length > 0 && (
        <ul className="small muted" style={{ margin: "12px 0 0", paddingLeft: 18 }} aria-label="Baserunning">
          {running.map((r) => {
            const credit = side ? r.wpa_mine! : r.batting_team === "home" ? r.wpa_home : -r.wpa_home;
            return (
              <li key={r.event_num}>
                {halfInning(r.inning, r.half)} {r.text} ·{" "}
                <span className={credit >= 0 ? "delta-up" : "delta-down"}>{wpa(credit)}</span>
                {side ? "" : ` for ${detail.linescore[r.batting_team].player}`}
              </li>
            );
          })}
        </ul>
      )}
      {detail.quit && (
        <p className="small muted" style={{ margin: "8px 0 0" }}>
          The quit moved {side ? "your" : `${detail.linescore.home.player}'s`} win probability{" "}
          {wpa(side === "away" ? -detail.quit.wpa_home : detail.quit.wpa_home)}; nobody is credited with that.
        </p>
      )}
    </>
  );
}
