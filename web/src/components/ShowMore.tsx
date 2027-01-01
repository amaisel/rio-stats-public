/** The "Show N more with under …" toggle under a table or grid that folds thin samples away. */
export function ShowMore({ folded, open, onToggle, under }: {
  folded: number; open: boolean; onToggle: () => void; /** e.g. "20 PA" */ under: string;
}) {
  if (folded <= 0) return null;
  return (
    <button className="linkish small show-more" aria-expanded={open} onClick={onToggle}>
      {open ? `Hide the ${folded} with under ${under}` : `Show ${folded} more with under ${under}`}
    </button>
  );
}
