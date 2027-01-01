import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import type { PitcherStats, Whose } from "../api";
import { ip, num, pct, rate, wpa } from "../format";
import { StatTable, type Column } from "./StatTable";
import { ShowMore } from "./ShowMore";
import { MIN_OUTS, splitSample } from "../sample";

/** ERA- and FIP-: 100 is the league in your games, lower is better. */
function minus(v: number | null | undefined) {
  if (v == null) return <span className="muted">—</span>;
  const r = Math.round(v);
  return <span className={r <= 90 ? "delta-up" : r >= 110 ? "delta-down" : ""}>{r}</span>;
}

/** The headline numbers for a pitcher or a staff, as tiles. */
export function PitchingTiles({ s }: { s: PitcherStats }) {
  const p = s.pitching;
  return (
    <div className="tiles">
      <div className="tile"><div className="label">ERA</div><div className="value">{num(p.ERA)}</div>
        <div className="sub">ERA- {p.ERA_minus == null ? "—" : Math.round(p.ERA_minus)} · league {num(s.lg.ERA)}</div></div>
      <div className="tile"><div className="label">FIP</div><div className="value">{num(p.FIP)}</div>
        <div className="sub">FIP- {p.FIP_minus == null ? "—" : Math.round(p.FIP_minus)} · from K, BB and HR</div></div>
      <div className="tile"><div className="label">WHIP</div><div className="value">{num(p.WHIP)}</div>
        <div className="sub">{ip(p.outs)} IP · {s.games} game{s.games === 1 ? "" : "s"}</div></div>
      <div className="tile"><div className="label">Strikeouts</div><div className="value">{pct(p.K_pct)}</div>
        <div className="sub">{p.K} K · {num(p.K9, 1)} per 9</div></div>
      <div className="tile"><div className="label">AVG against</div><div className="value">{rate(s.against.AVG)}</div>
        <div className="sub">xBA {rate(s.pitches.xBA)} · wOBA {rate(s.against.wOBA)}</div></div>
      <div className="tile"><div className="label">Whiff %</div><div className="value">{pct(s.pitches.whiff_pct)}</div>
        <div className="sub">chase {pct(s.pitches.chase_pct)} · WPA {wpa(s.wpa)}</div></div>
    </div>
  );
}

function Row({ k, v, title }: { k: string; v: ReactNode; title?: string }) {
  return <div className="statgrid-row" title={title}><dt>{k}</dt><dd>{v}</dd></div>;
}

/** What the tiles don't already say, in three groups (runs, batters, pitches), folded
 *  under "More numbers": every number appears once on the screen. */
export function PitchingAdvanced({ s }: { s: PitcherStats }) {
  const p = s.pitching;
  const a = s.against;
  const walks = (p.BB ?? 0) + (p.HBP ?? 0) > 0;
  return (
    <details className="more-numbers">
      <summary>More numbers: runs allowed, BABIP, left on base, zone and swing rates</summary>
      <div className="statgrid">
        <section>
          <h3>Runs</h3>
          <dl>
            <Row k="RA9" v={num(p.RA9)} title="All runs per 9 innings, earned or not" />
            <Row k="ERA (regressed)" v={num(p.ERA_reg)} title="ERA pulled toward the league until about 20 innings" />
            <Row k="Left on base" v={pct(p.LOB_pct)} title="LOB%: (H + BB + HBP − R) / (H + BB + HBP − 1.4 HR)" />
          </dl>
        </section>
        <section>
          <h3>Batters</h3>
          <dl>
            <Row k="Batters faced" v={p.BF ?? "—"} />
            {walks && <Row k="BB %" v={pct(p.BB_pct, 1)} title="Walks per batter faced" />}
            <Row k="HR / 9" v={num(p.HR9)} />
            <Row k="BABIP" v={rate(p.BABIP)} title="Hits on balls in play (homers out); the box has no sacrifices, so they count as balls in play" />
            {walks
              ? <Row k="OBP / SLG against" v={`${rate(a.OBP)} / ${rate(a.SLG)}`} title="Batting against, from the plays" />
              : <Row k="SLG against" v={rate(a.SLG)} title="Slugging against, from the plays" />}
          </dl>
        </section>
        <section>
          <h3>Pitches</h3>
          <dl>
            <Row k="Pitches" v={s.pitches.pitches} />
            <Row k="Per out" v={num(p.pitches_per_out, 1)} />
            <Row k="Swing %" v={pct(s.pitches.swing_pct)} title="Swings per pitch (a bunt isn't a swing)" />
            <Row k="Zone %" v={pct(s.pitches.zone_pct)} title="Pitches in the strike zone" />
            <Row k="Star pitches" v={pct(s.pitches.star_pct)} />
          </dl>
        </section>
      </div>
    </details>
  );
}

/** Every pitcher on a side, with the staff as a totals row. `onPick` makes the names
 *  buttons that pick a pitcher; otherwise they link to the Pitching page. */
/** Columns shown under "Key stats": one rate each for runs, strikeouts, contact and wins. */
const MAIN_COLS = new Set(["char", "IP", "ERAm", "FIPm", "K", "whiff", "AVG", "wpa"]);

export function PitchingTable({ rows, total, whose, pick, onPick, wide = false }: {
  rows: PitcherStats[]; total?: PitcherStats; whose: Whose; pick?: string; onPick?: (c: string) => void;
  /** Every column, not just MAIN_COLS: the panel heading's ColumnsToggle sets it. */
  wide?: boolean;
}) {
  const [all, setAll] = useState(false);
  const cols: Column<PitcherStats>[] = [
    { key: "char", label: "Pitcher", value: (r) => r.char,
      render: (r) => r === total ? <strong>All</strong> : onPick
        ? <button className={`linkish${r.char === pick ? " on" : ""}`} aria-pressed={r.char === pick}
                  onClick={() => onPick(r.char === pick ? "" : r.char)}>{r.char}</button>
        : <Link to={`/pitching?side=${whose}&char=${encodeURIComponent(r.char)}`}>{r.char}</Link> },
    { key: "G", label: "G", value: (r) => r.games },
    { key: "IP", label: "IP", value: (r) => r.pitching.outs, render: (r) => ip(r.pitching.outs) },
    { key: "ERA", label: "ERA", lowFirst: true, value: (r) => r.pitching.ERA, render: (r) => num(r.pitching.ERA) },
    { key: "ERAm", label: "ERA-", lowFirst: true, title: "ERA vs the league in your games: 100 = average, lower is better", value: (r) => r.pitching.ERA_minus, render: (r) => minus(r.pitching.ERA_minus) },
    { key: "FIP", label: "FIP", lowFirst: true, title: "Fielding-independent pitching", value: (r) => r.pitching.FIP, render: (r) => num(r.pitching.FIP) },
    { key: "FIPm", label: "FIP-", lowFirst: true, title: "FIP vs the league's ERA: 100 = average", value: (r) => r.pitching.FIP_minus, render: (r) => minus(r.pitching.FIP_minus) },
    { key: "WHIP", label: "WHIP", lowFirst: true, value: (r) => r.pitching.WHIP, render: (r) => num(r.pitching.WHIP) },
    { key: "K", label: "K %", title: "Strikeouts per batter faced", value: (r) => r.pitching.K_pct, render: (r) => pct(r.pitching.K_pct) },
    { key: "HR9", label: "HR/9", lowFirst: true, value: (r) => r.pitching.HR9, render: (r) => num(r.pitching.HR9, 1) },
    { key: "BABIP", label: "BABIP", lowFirst: true, value: (r) => r.pitching.BABIP, render: (r) => rate(r.pitching.BABIP) },
    { key: "AVG", label: "AVG vs", lowFirst: true, title: "Batting average against, from the plays", value: (r) => r.against.AVG, render: (r) => rate(r.against.AVG) },
    { key: "wOBA", label: "wOBA vs", lowFirst: true, title: "wOBA against, from the plays", value: (r) => r.against.wOBA, render: (r) => rate(r.against.wOBA) },
    { key: "xBA", label: "xBA vs", lowFirst: true, title: "Expected hits per at-bat from contact odds", value: (r) => r.pitches.xBA, render: (r) => rate(r.pitches.xBA) },
    { key: "whiff", label: "Whiff %", title: "Misses per swing", value: (r) => r.pitches.whiff_pct, render: (r) => pct(r.pitches.whiff_pct) },
    { key: "LOB", label: "LOB %", title: "Runners left on base", value: (r) => r.pitching.LOB_pct, render: (r) => pct(r.pitching.LOB_pct) },
    { key: "wpa", label: "WPA", title: "Win probability added on the mound", value: (r) => r.wpa, render: (r) => wpa(r.wpa) },
  ];
  // A picked pitcher stays in the table even under the bar.
  const { kept, folded } = splitSample(rows, (r) => r.pitching.outs >= MIN_OUTS || r.char === pick);
  return (
    <>
      <StatTable rows={all ? rows : kept} columns={wide ? cols : cols.filter((c) => MAIN_COLS.has(c.key))} initialSort="IP"
                 rowKey={(r) => r.char} footer={total}
                 caption={`ERA- and FIP- put runs against the league in your games: 100 is average, lower is better.${wide ? " ERA, FIP and HR/9 are per 9 innings; most games are shorter." : ""}`} />
      <div className="table-toggles">
        <ShowMore folded={folded} open={all} onToggle={() => setAll(!all)} under={`${MIN_OUTS / 3} innings`} />
      </div>
    </>
  );
}
