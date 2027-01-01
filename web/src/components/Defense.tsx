import { Link } from "react-router-dom";
import type { FieldingPlay, GameDetail, Side } from "../api";
import { halfInning } from "../format";
import { Runs } from "./Runs";

const KIND: Record<FieldingPlay["kind"], string> = { range: "Range", arm: "Arm", dp: "Double play" };

function PlayLine({ label, p, onWatch }: { label: string; p: FieldingPlay; onWatch?: (ev: number) => void }) {
  return (
    <div className="def-play">
      <div className="def-play-head">
        <span className="small muted">{label}</span>{" "}
        <b>{p.char}</b> <span className="muted small">{p.pos} · {KIND[p.kind]}</span>{" "}
        <Runs v={p.runs} digits={2} /> <span className="muted small">runs</span>
      </div>
      <div className="small">
        {halfInning(p.inning, p.half)} {p.description.replace(/^(Top|Bot) \d+\s*/, "")}
        {p.misplay ? <span className="muted"> · {p.misplay}</span> : null}
        {p.error ? <span className="muted"> · {p.error} error</span> : null}
        {onWatch && <> · <button className="link-button" onClick={() => onWatch(p.event_num)}>Watch</button></>}
      </div>
    </div>
  );
}

/** Each side's defense in one game. The recap's `summary` is each side's runs saved by part and
 *  the best and worst plays; the box score's `fielders` is each side's fielders, one row each. */
export function Defense({ detail, onWatch, view = "summary" }: {
  detail: GameDetail; onWatch?: (ev: number) => void; view?: "summary" | "fielders";
}) {
  const f = detail.fielding;
  if (!f) return null;
  const mine = detail.game.my_side;
  const sides: Side[] = mine === "home" ? ["home", "away"] : ["away", "home"];
  const name = (s: Side) => detail.linescore[s].player;
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>{view === "fielders" ? "Fielders" : "Defense"}</h2>
        <span className="note">runs saved against an average fielder on the same balls · <Link to="/fielding">all fielding</Link></span>
      </div>
      <div className="grid grid-2">
        {sides.map((s) => {
          const t = f.teams[s];
          const fielders = f.fielders.filter((x) => x.team === s && (x.balls || x.arm_chances || x.dp_chances))
            .sort((a, b) => b.runs - a.runs);
          return (
            <div key={s} className={`def-side def-${s === mine ? "you" : "opp"}`}>
              <h3>{name(s)}</h3>
              {view === "summary" ? <>
              <div className="def-total">
                <span className="def-runs"><Runs v={t.runs} /></span>
                <span className="small muted"> runs · <Runs v={t.hits_saved} /> hits saved on {t.balls} balls</span>
              </div>
              <div className="small muted def-parts">
                Range <Runs v={t.range_runs} /> · Arm <Runs v={t.arm_runs} /> · DP <Runs v={t.dp_runs} />
                {t.errors ? ` · ${t.errors} error${t.errors === 1 ? "" : "s"}` : ""}
                {t.misplays ? ` · ${t.misplays} misplay${t.misplays === 1 ? "" : "s"}` : ""}
              </div>
              </> : (
              <table className="stats def-table">
                <thead><tr><th scope="col">Fielder</th><th scope="col">Pos</th><th scope="col">Balls</th><th scope="col">Hits saved</th><th scope="col">Runs</th></tr></thead>
                <tbody>
                  {fielders.map((x) => (
                    <tr key={`${x.char}:${x.pos}`}>
                      <td><Link to={`/characters/${encodeURIComponent(x.char)}`}>{x.char}</Link></td>
                      <td>{x.pos}</td>
                      <td>{x.balls}</td>
                      <td><Runs v={x.hits_saved} /></td>
                      <td><Runs v={x.runs} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
              )}
            </div>
          );
        })}
      </div>
      {view === "summary" && (f.best_play || f.worst_play) && (
        <div className="def-plays">
          {f.best_play && <PlayLine label="Best play" p={f.best_play} onWatch={onWatch} />}
          {f.worst_play && <PlayLine label="Costliest play" p={f.worst_play} onWatch={onWatch} />}
        </div>
      )}
    </section>
  );
}
