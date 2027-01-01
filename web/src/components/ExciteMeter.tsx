/** What the excitement number is: story.py scales it to a game of EXCITEMENT_REF_INNINGS. */
export const EXCITE_TITLE =
  "Every swing in win probability, added up and adjusted to a 5-inning game, so a long game doesn't win just by being long. Bigger = more back-and-forth.";

/** The label's level (0 to 4, from the server) as lit segments. */
export function ExciteMeter({ level }: { level: number }) {
  return (
    <span className="excite-meter" aria-hidden="true">
      {[1, 2, 3, 4].map((n) => <i key={n} className={level >= n ? "on" : ""} />)}
    </span>
  );
}
