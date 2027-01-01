import { Link } from "react-router-dom";
import type { ParkTour as Tour } from "../api";
import { feet, pct } from "../format";

function record(p: { w: number; l: number; t: number }): string {
  return p.t ? `${p.w}–${p.l}–${p.t}` : `${p.w}–${p.l}`;
}

/** Your line at each stadium, beside the snapshot's park factor. */
export function ParkTour({ tour }: { tour: Tour }) {
  return (
    <section className="panel" aria-label="Park tour">
      <div className="panel-head">
        <h2>Park tour</h2>
        <span className="note">
          Your record at each stadium, beside the snapshot's park factor{tour.label ? ` (${tour.label})` : ""}. Above 1 plays bigger.
        </span>
      </div>
      {tour.parks.length ? (
        <div className="table-wrap">
          <table className="stats">
            <thead>
              <tr>
                <th scope="col">Stadium</th>
                <th scope="col">G</th>
                <th scope="col">W–L</th>
                <th scope="col" title="Runs you scored and runs you allowed">R</th>
                <th scope="col" title="Home runs per ball in play, on your side">HR / ball</th>
                <th scope="col" title="Average distance of your fly balls">Fly distance</th>
                <th scope="col" title="The snapshot's park factor. Above 1 plays bigger than the pool.">Factor</th>
              </tr>
            </thead>
            <tbody>
              {tour.parks.map((p) => (
                <tr key={p.stadium}>
                  <td><Link to={`/games?stadium=${encodeURIComponent(p.stadium)}`}>{p.stadium}</Link></td>
                  <td>{p.g}</td>
                  <td>{record(p)}</td>
                  <td>{p.scored}–{p.allowed}</td>
                  <td>{p.bip ? `${p.hr} · ${pct(p.hr_rate)}` : "—"}</td>
                  <td>{p.flies ? feet(p.fly_distance) : "—"}</td>
                  <td>{p.factor == null ? "—" : p.factor.toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <p className="muted">No games at a stadium yet.</p>}
      {tour.unplayed.length > 0 && (
        <p className="small muted park-unplayed">
          In the factor table, not played yet: {tour.unplayed.map((p) => `${p.stadium} ${p.factor.toFixed(2)}`).join(" · ")}.
        </p>
      )}
    </section>
  );
}
