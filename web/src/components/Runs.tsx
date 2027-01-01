import { runs } from "../format";

/** Signed runs, green when they helped and red when they hurt. */
export function Runs({ v, digits = 1, quiet = 0.05 }: { v: number | null | undefined; digits?: number; quiet?: number }) {
  if (v == null) return <span className="muted">—</span>;
  const cls = v >= quiet ? "delta-up" : v <= -quiet ? "delta-down" : "";
  return <span className={cls}>{runs(v, digits)}</span>;
}
