import { Link } from "react-router-dom";
import type { LineupSlot, Whose } from "../api";

const WHOSE: Record<Whose, string> = {
  mine: "Your side, by the spot in the order.",
  opp: "The other side, by the spot in the order.",
  all: "Both sides, by the spot in the order.",
};

/** Season plate appearances, hits, homers and RBI for each batting-order spot. */
/** Characters named per spot, most plate appearances first; the rest are "+N more". */
const TOP_WHO = 3;

export function Lineup({ slots, whose }: { slots: LineupSlot[]; whose: Whose }) {
  const empty = slots.every((s) => s.pa === 0);
  return (
    <section className="panel" aria-label="Lineup slots">
      <div className="panel-head">
        <h2>Lineup slots</h2>
        <span className="note">{WHOSE[whose]} Cleanup is the 4th spot.</span>
      </div>
      {empty ? <p className="muted">No plate appearances yet.</p> : (
        <div className="table-wrap">
          <table className="stats lineup">
            <thead>
              <tr>
                <th scope="col">Spot</th>
                <th scope="col">PA</th>
                <th scope="col">H</th>
                <th scope="col">HR</th>
                <th scope="col">RBI</th>
                <th scope="col">Who</th>
              </tr>
            </thead>
            <tbody>
              {slots.map((s) => (
                <tr key={s.slot}>
                  <th scope="row">{s.place}. {s.name}</th>
                  <td>{s.pa}</td>
                  <td>{s.h}</td>
                  <td>{s.hr}</td>
                  <td>{s.rbi}</td>
                  <td className="slot-who">
                    {s.chars.length ? s.chars.slice(0, TOP_WHO).map((c, i) => (
                      <span key={c.char}>
                        {i > 0 && ", "}
                        <Link to={`/characters/${encodeURIComponent(c.char)}?side=${whose}`}>{c.char}</Link>
                        {s.chars.length > 1 && <span className="muted"> {c.pa}</span>}
                      </span>
                    )) : <span className="muted">—</span>}
                    {s.chars.length > TOP_WHO && (
                      <span className="muted" title={s.chars.slice(TOP_WHO).map((c) => `${c.char} ${c.pa}`).join(", ")}>
                        {" "}+{s.chars.length - TOP_WHO} more
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
