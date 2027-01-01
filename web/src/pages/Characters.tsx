import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useApi, type CharSummary, type LineupSlot, type TeamStats, type Trophies, type Whose } from "../api";
import { Lineup } from "../components/Lineup";
import { CharCard } from "../components/CharCard";
import { StatTable, type Column } from "../components/StatTable";
import { Async } from "../components/Status";
import { WhosePicker } from "../components/Whose";
import { PageHead } from "../components/PageHead";
import { Runs } from "../components/Runs";
import { useWhose } from "../hooks";
import { MIN_PA, hasWalks, splitSample } from "../sample";
import { ShowMore } from "../components/ShowMore";
import { Rivals } from "../components/Rivals";
import { ip, num, wpa } from "../format";

/** The name the totals row goes by; it gets no link. */
const TOTAL = "All";

function charLink(c: CharSummary, whose: Whose) {
  if (c.char === TOTAL && !c.form) return <strong>All</strong>;
  return <Link to={`/characters/${encodeURIComponent(c.char)}?side=${whose}`}>{c.char}</Link>;
}

/** Each character whole: a few numbers each for the bat, the arm, the glove and wins.
 *  One row per character in a single discipline, with every column, is on Hitting,
 *  Pitching and Fielding. */
const allRound = (whose: Whose): Column<CharSummary>[] => [
  { key: "char", label: "Character", value: (c) => c.char, render: (c) => charLink(c, whose) },
  { key: "games", label: "G", value: (c) => c.games },
  { key: "PA", label: "PA", value: (c) => c.batting.PA },
  { key: "wrc", label: "wRC+", title: "Runs created vs. the league in your games, park-adjusted; 100 = average", value: (c) => c.batting.wRC_plus, render: (c) => c.batting.wRC_plus == null ? "—" : Math.round(c.batting.wRC_plus) },
  { key: "abhr", label: "AB/HR", title: "At-bats per home run: lower means more power (— without a homer)", lowFirst: true, value: (c) => c.batting.AB_HR ?? null, render: (c) => num(c.batting.AB_HR ?? null, 1) },
  { key: "IP", label: "IP", value: (c) => c.pitching?.outs ?? 0, render: (c) => (c.pitching?.outs ? ip(c.pitching.outs) : "—") },
  { key: "ERA", label: "ERA", title: "Earned runs per 9 innings (most games are shorter). The Pitching page has ERA- and the rest.", value: (c) => (c.pitching?.outs ? c.pitching.ERA : null), render: (c) => (c.pitching?.outs ? num(c.pitching.ERA) : "—") },
  { key: "fld", label: "Fld runs", title: "Fielding runs: runs saved in the field against an average fielder on the same balls, every position summed. See the Fielding page.",
    value: (c) => c.fielding_runs, render: (c) => <Runs v={c.fielding_runs} /> },
  { key: "wpab", label: "Bat WPA", title: "Win probability added at the plate", value: (c) => c.wpa.batting, render: (c) => wpa(c.wpa.batting) },
  { key: "wpap", label: "Pitch WPA", title: "Win probability added on the mound", value: (c) => c.wpa.pitching, render: (c) => wpa(c.wpa.pitching) },
  { key: "wpa", label: "WPA", title: "All the wins this character added: batting, pitching and baserunning (+0.10 = one tenth of a win)",
    value: (c) => c.wpa.batting + c.wpa.pitching + c.wpa.baserunning, render: (c) => <strong>{wpa(c.wpa.batting + c.wpa.pitching + c.wpa.baserunning)}</strong> },
];

/** The side as one team, as a totals row under the table. */
function totalRow(t: TeamStats): CharSummary {
  return {
    char: TOTAL, games: t.record.G, batting: t.batting, wOBA_regressed: t.regressed.wOBA, regressed: t.regressed, lg: t.lg,
    park_factor: t.park_factor, pitching: t.pitching.team.pitching, wpa: t.wpa, league: null, fielding_runs: t.fielding_runs,
  } as CharSummary;
}

const INTRO: Record<Whose, string> = {
  mine: "Each character on your side as a whole: bat, arm and glove. Hitting, Pitching and Fielding rank them one at a time.",
  opp: "Each character you played against, as a whole. Hitting, Pitching and Fielding rank them one at a time.",
  all: "Every character in every game, both sides, as a whole.",
};

export function Characters() {
  const [params, setParams] = useSearchParams();
  const [whose, setWhose] = useWhose();
  const view = params.get("view") === "table" ? "table" : "cards";
  const setParam = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    next.set(k, v);
    setParams(next, { replace: true });
  };
  const [allChars, setAllChars] = useState(false);
  const state = useApi<CharSummary[]>(`/api/characters?side=${whose}`);
  // The team line is the table's totals row.
  const team = useApi<TeamStats>(`/api/team?side=${whose}`);
  const lineup = useApi<LineupSlot[]>(`/api/lineup?side=${whose}`);
  const trophies = useApi<Trophies>(whose === "mine" ? "/api/trophies" : null);
  const streaks = new Map((trophies.data?.streaks.hitting ?? []).map((s) => [s.char, s]));
  // Lineup slots come back long before the characters, and the table's totals row needs
  // /api/team too: show everything together so the lineup doesn't appear first and then
  // get pushed down the page.
  const ready = !lineup.loading && !team.loading;
  const page = { ...state, data: ready ? state.data : null };
  return (
    <div className="stack">
      <PageHead
        title="Characters"
        intro={INTRO[whose]}
        actions={
          <>
            <WhosePicker value={whose} onChange={setWhose} />
            <div className="seg" role="group" aria-label="View">
              <button aria-pressed={view === "cards"} onClick={() => setParam("view", "cards")}>Cards</button>
              <button aria-pressed={view === "table"} onClick={() => setParam("view", "table")}>Table</button>
            </div>
          </>
        }
        about={
          <p>
            wRC+ and ERA are measured against every plate appearance in your games, yours and your opponent's, with games
            against the CPU and against people kept apart. WPA adds up the wins a character added at the plate, on the
            mound and on the bases. Each discipline has its own page with every column: Hitting (with each character
            against their community line), Pitching and Fielding.
          </p>
        }
      />
      <Async state={page}>
        {(chars) => {
          const walks = hasWalks(chars.map((c) => c.batting));
          if (view === "cards") {
            const played = chars.filter((c) => c.batting.PA > 0 || (c.pitching?.outs ?? 0) > 0);
            const { kept, folded } = splitSample(played, (c) => c.batting.PA >= MIN_PA);
            return (
              <div className="stack">
                <div>
                <ul className="ccards">
                  {(allChars ? played : kept)
                    .map((c) => <CharCard key={c.char} c={c} whose={whose} walks={walks} streak={streaks.get(c.char)} />)}
                </ul>
                <ShowMore folded={folded} open={allChars} onToggle={() => setAllChars(!allChars)} under={`${MIN_PA} PA`} />
                </div>
              </div>
            );
          }
          {
            const played = chars.filter((c) => c.batting.PA > 0 || (c.pitching?.outs ?? 0) > 0);
            const { kept, folded } = splitSample(played, (c) => c.batting.PA >= MIN_PA);
            return (
              <section className="panel">
                <div className="panel-head"><h2>Every character</h2>
                  <span className="note">each discipline in full: <Link to={`/hitting?side=${whose}`}>Hitting</Link>{" · "}
                    <Link to={`/pitching?side=${whose === "opp" ? "opp" : "mine"}`}>Pitching</Link>{" · "}
                    <Link to={`/fielding?side=${whose}`}>Fielding</Link></span></div>
                <StatTable rows={allChars ? played : kept} columns={allRound(whose)} phone={["char", "wrc", "ERA", "fld", "wpa"]}
                           initialSort="wpa" rowKey={(c) => c.char} footer={team.data ? totalRow(team.data) : undefined} />
                <ShowMore folded={folded} open={allChars} onToggle={() => setAllChars(!allChars)} under={`${MIN_PA} PA`} />
              </section>
            );
          }
        }}
      </Async>
      {/* The other side, ranked by what it did to you. */}
      {whose === "opp" && page.data && <Rivals opp={page.data} />}
      {page.data && <Async state={lineup}>{(slots) => <Lineup slots={slots} whose={whose} />}</Async>}
    </div>
  );
}
