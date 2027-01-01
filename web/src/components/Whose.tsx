import { WHOSE_LABEL, type Whose } from "../api";

const ALL: Whose[] = ["mine", "opp", "all"];

/** Segmented control for whose stats to show: the same words on every page. A page that
 *  can't show both sides at once (Team, Pitching) passes `only` and leaves "Both" out. */
export function WhosePicker({ value, onChange, only = ALL }: { value: Whose; onChange: (w: Whose) => void; only?: Whose[] }) {
  return (
    <div className="seg" role="group" aria-label="Whose stats">
      {only.map((w) => (
        <button key={w} aria-pressed={value === w} onClick={() => w !== value && onChange(w)}>{WHOSE_LABEL[w]}</button>
      ))}
    </div>
  );
}
