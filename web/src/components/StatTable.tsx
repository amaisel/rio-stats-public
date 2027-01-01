import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";

export interface Column<T> {
  key: string;
  label: string;
  title?: string;
  value: (row: T) => number | string | null | undefined;
  render?: (row: T) => ReactNode;
  /** Sort ascending first (e.g. ERA). */
  lowFirst?: boolean;
}

export function StatTable<T>({
  rows,
  columns,
  initialSort,
  rowKey,
  caption,
  footer,
  phone,
  phoneToggle = true,
  dense,
}: {
  rows: T[];
  columns: Column<T>[];
  initialSort?: string;
  rowKey: (row: T) => string | number;
  caption?: string;
  /** A totals row, pinned below the sorted rows. */
  footer?: T;
  /** On a phone, show only these columns and the one it's sorted by, with a button for
   *  the rest: a wide table otherwise scrolls its sort column off screen. */
  phone?: string[];
  /** The phone's own "All N columns" button. Off where the page has its own switch
   *  (ColumnsToggle), which then passes no `phone` for all columns. */
  phoneToggle?: boolean;
  /** Tighter cells and headings that may wrap, for a table in a half-width column. */
  dense?: boolean;
}) {
  const [wide, setWide] = useState(false);
  const [sort, setSort] = useState<{ key: string; desc: boolean }>(() => {
    const col = columns.find((c) => c.key === initialSort);
    return { key: initialSort ?? columns[0].key, desc: col ? !col.lowFirst : false };
  });

  const sorted = useMemo(() => {
    const col = columns.find((c) => c.key === sort.key);
    if (!col) return rows;
    return [...rows].sort((a, b) => {
      const va = col.value(a);
      const vb = col.value(b);
      if (va == null && vb == null) return 0;
      if (va == null) return 1; // nulls last regardless of direction
      if (vb == null) return -1;
      const cmp = typeof va === "number" && typeof vb === "number" ? va - vb : String(va).localeCompare(String(vb));
      return sort.desc ? -cmp : cmp;
    });
  }, [rows, columns, sort]);

  const narrow = phone && !wide;
  const hidden = (key: string) => !!narrow && key !== sort.key && !phone.includes(key);

  // Columns that just appeared (a Key stats / All stats switch, or the phone's button)
  // flash once, so the eye finds what was added. Not on the first render.
  // phone-hide only applies at phone width (CSS), so it only counts there.
  const onPhone = typeof window !== "undefined" && window.matchMedia("(max-width: 640px)").matches;
  const shown = columns.map((c) => c.key).filter((k) => !(onPhone && hidden(k))).join("|");
  const before = useRef<string | null>(null);
  const [fresh, setFresh] = useState<Set<string>>(() => new Set());
  useEffect(() => {
    const prev = before.current;
    before.current = shown;
    if (prev == null) return;
    const was = new Set(prev.split("|"));
    const added = shown.split("|").filter((k) => !was.has(k));
    if (!added.length) return;
    setFresh(new Set(added));
    const t = setTimeout(() => setFresh(new Set()), 900);
    return () => clearTimeout(t);
  }, [shown]);

  const cls = (key: string, base = "") =>
    `${base}${hidden(key) ? " phone-hide" : ""}${fresh.has(key) ? " fresh" : ""}`.trim() || undefined;
  return (
    <div className="table-wrap">
      <table className={dense ? "stats dense" : "stats"}>
        {caption && <caption className="small muted" style={{ textAlign: "left", captionSide: "bottom", paddingTop: 8 }}>{caption}</caption>}
        <thead>
          <tr>
            {columns.map((c) => {
              const active = sort.key === c.key;
              return (
                <th key={c.key} scope="col" className={cls(c.key, active ? "sorted" : "")} title={c.title}
                    aria-sort={active ? (sort.desc ? "descending" : "ascending") : "none"}>
                  <button onClick={() => setSort({ key: c.key, desc: active ? !sort.desc : !c.lowFirst })}>
                    {c.label}
                    <span aria-hidden="true" style={{ opacity: active ? 1 : 0 }}>{sort.desc ? "▾" : "▴"}</span>
                  </button>
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {sorted.map((r) => (
            <tr key={rowKey(r)}>
              {columns.map((c) => <td key={c.key} className={cls(c.key)}>{c.render ? c.render(r) : (c.value(r) ?? "—")}</td>)}
            </tr>
          ))}
        </tbody>
        {footer && (
          <tfoot>
            <tr>
              {columns.map((c) => <td key={c.key} className={cls(c.key)}>{c.render ? c.render(footer) : (c.value(footer) ?? "—")}</td>)}
            </tr>
          </tfoot>
        )}
      </table>
      {phone && phoneToggle && phone.length < columns.length && (
        <button className="linkish small phone-only" aria-expanded={wide} onClick={() => setWide(!wide)}>
          {wide ? "Fewer columns" : `All ${columns.length} columns`}
        </button>
      )}
    </div>
  );
}
