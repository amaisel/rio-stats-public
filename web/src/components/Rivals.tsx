import { Link } from "react-router-dom";
import type { CharSummary } from "../api";
import { ip, num, rate, wpa } from "../format";

const MIN_PA = 5;
const MIN_OUTS = 9;

function Row({ c, line, value }: { c: CharSummary; line: string; value: number }) {
  return (
    <li>
      <span className="rival-top">
        <Link to={`/characters/${encodeURIComponent(c.char)}?side=opp`} className="rival-name">{c.char}</Link>
        <span className={`rival-wpa ${value >= 0 ? "delta-up" : "delta-down"}`}>{wpa(value)}</span>
      </span>
      <span className="rival-line">{line}</span>
    </li>
  );
}

function batLine(c: CharSummary) {
  const b = c.batting;
  return `${b.H}-for-${b.AB}${b.HR ? `, ${b.HR} HR` : ""} · ${rate(b.AVG)} AVG`;
}

function pitLine(c: CharSummary) {
  const p = c.pitching!;
  return `${ip(p.outs)} IP · ${num(p.ERA)} ERA · ${p.K} K`;
}

/** Opponents measured by what they did to you: their WPA, shown from your side (what
 *  they cost you, or what you took from them). */
export function Rivals({ opp }: { opp: CharSummary[] }) {
  const batters = opp.filter((c) => c.batting.PA >= MIN_PA);
  const pitchers = opp.filter((c) => c.pitching && c.pitching.outs >= MIN_OUTS);
  const nemeses = [...batters].sort((a, b) => b.wpa.batting - a.wpa.batting).filter((c) => c.wpa.batting > 0).slice(0, 4);
  const aces = [...pitchers].sort((a, b) => b.wpa.pitching - a.wpa.pitching).filter((c) => c.wpa.pitching > 0).slice(0, 4);
  const victims = [...pitchers].sort((a, b) => a.wpa.pitching - b.wpa.pitching).filter((c) => c.wpa.pitching < 0).slice(0, 4);
  if (!nemeses.length && !aces.length && !victims.length) return null;
  const col = (title: string, note: string, rows: CharSummary[], kind: "bat" | "pit") => (
    <div>
      <h3>{title} <span className="muted small">· {note}</span></h3>
      {rows.length ? (
        <ol className="rivals-list">
          {rows.map((c) => (
            <Row key={c.char} c={c} line={kind === "bat" ? batLine(c) : pitLine(c)}
                 value={-(kind === "bat" ? c.wpa.batting : c.wpa.pitching)} />
          ))}
        </ol>
      ) : <p className="muted small">Nobody yet.</p>}
    </div>
  );
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>Rivals</h2>
        <span className="note">opponents ranked by the win probability they cost you, or you took from them</span>
      </div>
      <div className="rivals">
        {col("Nemeses", `batters who hurt you most, ${MIN_PA}+ PA`, nemeses, "bat")}
        {col("Toughest arms", `pitchers who held you down, ${MIN_OUTS / 3}+ IP`, aces, "pit")}
        {col("Favorite victims", "pitchers you feast on", victims, "pit")}
      </div>
    </section>
  );
}
