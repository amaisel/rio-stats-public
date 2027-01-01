/** Key stats / All stats: the switch in a table's panel heading that shows its other
 *  columns. `adds` names what "All stats" brings in (its tooltip). */
export function ColumnsToggle({ wide, onChange, adds }: {
  wide: boolean; onChange: (wide: boolean) => void; adds: string;
}) {
  return (
    <div className="seg seg-sm" role="group" aria-label="Columns">
      <button aria-pressed={!wide} onClick={() => onChange(false)}>Key stats</button>
      <button aria-pressed={wide} onClick={() => onChange(true)} title={`Adds ${adds}`}>All stats</button>
    </div>
  );
}
