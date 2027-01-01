import type { PitchMix as PitchMixData, PitchRates } from "../api";
import { pct } from "../format";

const PITCH_NAME: Record<string, string> = { ChangeUp: "Changeup", Charge: "Charge", Curve: "Curve" };

const PARTS = [
  { key: "1B" as const, color: "var(--you)", word: "singles" },
  { key: "xbh" as const, color: "var(--opp)", word: "doubles or triples" },
  { key: "HR" as const, color: "var(--s3)", word: "homers" },
];

function facts(r: PitchRates, zone?: { out: number; n: number }, stars?: number): string {
  const speed = r.avg_speed != null ? `${Math.round(r.avg_speed)} avg` : null;
  const wide = zone ? (zone.out ? `${zone.out} of ${zone.n} left the zone` : "all in the zone") : null;
  const star = stars ? `${stars} star pitch${stars === 1 ? "" : "es"}` : null;
  return [r.n === 1 ? "1 met the bat" : `${r.n} met the bat`, speed, wide, star].filter(Boolean).join(" · ");
}

function Bar({ name, r, sub, note }: { name: string; r: PitchRates; sub?: boolean; note?: string }) {
  const o = r.outcomes;
  const parts = [
    { key: "1B", n: o["1B"], color: PARTS[0].color, word: PARTS[0].word },
    { key: "xbh", n: o["2B"] + o["3B"], color: PARTS[1].color, word: PARTS[1].word },
    { key: "HR", n: o.HR, color: PARTS[2].color, word: PARTS[2].word },
  ];
  const desc = r.ended
    ? `${name}: ${r.ended} ended an at-bat, ${pct(r.hit_rate)} hits (${parts.map((p) => `${p.n} ${p.word}`).join(", ")})`
    : `${name}: the bat met ${r.n}, none ended the at-bat`;
  return (
    <li className={`obar${sub ? " sub" : ""}`} aria-label={desc} title={desc}>
      <div className="obar-name">
        {name}
        <span className="obar-n">{note ?? `${r.ended} ended`}</span>
      </div>
      <div className="obar-track" aria-hidden="true">
        {r.ended > 0 && parts.map((p) => p.n > 0 && (
          <i key={p.key} style={{ width: `${(p.n / r.ended) * 100}%`, background: p.color }} />
        ))}
      </div>
      <div className="obar-val">{pct(r.hit_rate)}</div>
    </li>
  );
}

/** Hit rates this close across pitch types (with enough balls each) say the pitch barely mattered. */
const SAME_GAP = 0.08;
const SAME_MIN_ENDED = 20;

/** One sentence on whether the pitch type mattered; `same` when it didn't, so the bars can fold. */
function verdict(types: PitchMixData["types"]): { text: string; same: boolean } | null {
  const big = types.filter((t) => t.ended >= SAME_MIN_ENDED && t.hit_rate != null);
  if (big.length < 2) return null;
  const sorted = [...big].sort((a, b) => b.hit_rate! - a.hit_rate!);
  const hi = sorted[0], lo = sorted[sorted.length - 1];
  const name = (t: typeof hi) => (PITCH_NAME[t.pitch_type] ?? t.pitch_type).toLowerCase();
  if (hi.hit_rate! - lo.hit_rate! < SAME_GAP) {
    return { same: true, text: `The pitch barely mattered: ${pct(lo.hit_rate)} to ${pct(hi.hit_rate)} of balls became hits off each of ${sorted.map(name).join(", ")}.` };
  }
  return { same: false, text: `Balls off the ${name(hi)} became hits most often (${pct(hi.hit_rate)}), off the ${name(lo)} least (${pct(lo.hit_rate)}).` };
}

/** Curve, charge and changeup: speed, the zone, charge quality, and the rare star pitch. */
export function PitchMix({ mix }: { mix: PitchMixData }) {
  const fp = mix.first_pitch;
  const share = fp.pa ? pct(fp.ended / fp.pa) : null;
  if (!mix.types.length && !fp.pa) return <p className="muted">No pitches yet.</p>;
  const v = verdict(mix.types);
  const bars = mix.types.length ? (
        <ul className="obars pitch-bars" aria-label="Hit rate by pitch type">
          {mix.types.map((t) => (
            <li key={t.pitch_type} className="pitch-type-block">
              <p className="pitch-facts">{facts(t, { out: t.out_zone, n: t.n }, t.stars)}</p>
              <ul className="obars">
                <Bar name={PITCH_NAME[t.pitch_type] ?? t.pitch_type} r={t} />
                {t.charges.map((c) => (
                  <Bar
                    key={c.charge_type}
                    name={c.charge_type}
                    r={c}
                    sub
                    note={`${c.ended} ended${c.avg_speed != null ? ` · ${Math.round(c.avg_speed)} avg` : ""}`}
                  />
                ))}
              </ul>
            </li>
          ))}
        </ul>
  ) : <p className="muted">No pitch met the bat.</p>;
  return (
    <div className="pitch-mix">
      <p className="pitch-lead">
        {v && <>{v.text} </>}
        {fp.pa > 0 && <>{fp.ended} of {fp.pa} at-bats ended on the first pitch{share ? ` (${share})` : ""}.</>}
        {mix.stars > 0 && <> {mix.stars} star pitch{mix.stars === 1 ? "" : "es"}.</>}
      </p>
      {v?.same ? <details><summary className="small">Each pitch and charge</summary>{bars}</details> : bars}
    </div>
  );
}
