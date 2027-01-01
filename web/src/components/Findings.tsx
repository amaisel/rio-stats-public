import type { LabNote } from "../api";

/** The cards a stat page opens with: a number, what it's the number of, and one sentence
 *  behind it (findings.py, and queries.lab_notes on the hitting lab). `skip` drops cards
 *  whose number the page's own tiles already show. */
export function Findings({ notes, skip = [], label = "What stands out" }: { notes: LabNote[]; skip?: string[]; label?: string }) {
  const shown = notes.filter((n) => !skip.includes(n.key));
  if (!shown.length) return null;
  return (
    <section aria-label={label} className="findings">
      {shown.map((n) => (
        <div key={n.key} className={`finding finding-${n.key}`}>
          <div className="finding-stat">{n.stat}</div>
          <div className="finding-cap">{n.caption}</div>
          <p>{n.text}</p>
        </div>
      ))}
    </section>
  );
}
