import { Link } from "react-router-dom";
import type { Chase } from "../api";

function line(c: Chase): React.ReactNode {
  const noun = c.key === "hit_streak" ? "hitting streak" : "winning streak";
  const who = c.char ? <><Link to={`/characters/${encodeURIComponent(c.char)}?side=mine`}>{c.char}</Link>'s</> : "Your";
  const next = c.key === "hit_streak" ? "a hit" : "a win";
  const what = <>{who} <strong>{c.current}-game {noun}</strong></>;
  if (c.own) return <>{what} is the record: {next} next game extends it.</>;
  if (c.current === c.record) return <>{what} ties the record ({c.record}): {next} next game breaks it.</>;
  const gap = c.record - c.current;
  return <>{what} is {gap === 1 ? "one game" : `${gap} games`} from tying the record ({c.record}).</>;
}

/** Streaks the next game could extend or break. */
export function Chases({ chases }: { chases: Chase[] }) {
  if (!chases.length) return null;
  return (
    <section className="chases" aria-label="On the line next game">
      <span className="chases-title">On the line</span>
      <ul>
        {chases.slice(0, 3).map((c) => <li key={`${c.key}-${c.char ?? "team"}`}>{line(c)}</li>)}
      </ul>
    </section>
  );
}
