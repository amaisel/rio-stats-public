import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ColumnsToggle } from "../components/ColumnsToggle";
import { PageHead } from "../components/PageHead";
import { PitchingSection } from "../components/Pitching";
import { PitchingAdvanced, PitchingTable, PitchingTiles } from "../components/PitchingStats";
import { Async, settled } from "../components/Status";
import { Findings } from "../components/Findings";
import { WhosePicker } from "../components/Whose";
import { useApi, type PitchingStats } from "../api";
import { useLastLoaded, useWhose } from "../hooks";

/** Every game: your pitchers or the CPU's ("Opponents"). "Both" on another page means yours here. */
export function Pitching() {
  const [whose, setWhose] = useWhose();
  const side = whose === "opp" ? "opp" : "mine";
  const [params, setParams] = useSearchParams();
  const char = params.get("char") ?? "";
  // A pitcher picked on one side isn't one on the other: switching starts at the top one.
  const switchSide = (s: "mine" | "opp") => {
    setWhose(s);
    const next = new URLSearchParams(params);
    next.set("side", s);
    next.delete("char");
    setParams(next, { replace: true });
  };
  const setChar = (c: string) => {
    const next = new URLSearchParams(params);
    if (c) next.set("char", c); else next.delete("char");
    next.set("side", side);
    setParams(next, { replace: true });
  };
  const stats = useLastLoaded(useApi<PitchingStats>(`/api/pitching/stats?side=${side}`));
  const [wide, setWide] = useState(false);
  const who = side === "opp" ? "the CPU's pitchers" : "your pitchers";
  return (
    <div className="stack">
      <PageHead
        title="Pitching"
        intro="How your pitchers did overall and one by one, what each throws, how batters do against every pitch, and what follows what."
        actions={
          <WhosePicker value={side} onChange={(w) => switchSide(w === "opp" ? "opp" : "mine")} only={["mine", "opp"]} />
        }
        about={<>
          <p>Every pitch from your games, pickoff throws left out. Whiff % is misses over swings; a bunt isn't a swing.
            AVG, K % and xBA count the plate appearances that ended on that pitch.</p>
          <p>xBA against is expected hits per at-bat: a strikeout counts 0, and a ball in play counts its contact odds,
            the community's hit rate for balls struck like it (only cells with 20 or more community balls; bunts are
            left out). So xBA can rest on fewer at-bats than AVG.</p>
          <p>Overall: ERA, FIP and the rest come from the box score of every game. ERA- and FIP- put them against the
            league in your games (both teams, against the same kind of opponent): 100 is average, lower is better. Batting
            against (AVG, wOBA) comes from the plays, which can differ from the box by about a hit a game. LOB % is
            FanGraphs' (H + BB + HBP − R) / (H + BB + HBP − 1.4 HR). Zone % and Chase % use Rio's own strike zone.</p>
          <p>Opponents here are only the computer's pitchers, never a person you played online.</p>
        </>}
      />
      <Async state={stats}>
        {(d) => {
          const one = char ? d.pitchers.find((p) => p.char === char) : undefined;
          const s = one ?? d.team;
          return (
            <>
              {/* The staff's ERA- is already under the ERA tile. */}
              <Findings notes={d.notes} skip={["staff"]} />
              <section className="panel">
                <div className="panel-head">
                  <h2>Overall{one ? `: ${one.char}` : ""}</h2>
                  <label className="small">Pitcher{" "}
                    <select value={one ? char : ""} onChange={(e) => setChar(e.target.value)}>
                      <option value="">All {who}</option>
                      {d.pitchers.map((p) => <option key={p.char} value={p.char}>{p.char} · {Math.floor(p.pitching.outs / 3)} IP</option>)}
                    </select>
                  </label>
                </div>
                <PitchingTiles s={s} />
                <div style={{ marginTop: 24 }}><PitchingAdvanced s={s} /></div>
              </section>
              <section className="panel">
                <div className="panel-head">
                  <h2>By pitcher</h2>
                  <div className="head-tools">
                    <span className="note">pick one to see it above and in the arsenal</span>
                    <ColumnsToggle wide={wide} onChange={setWide} adds="ERA, FIP, WHIP, HR/9, BABIP, wOBA and xBA against, LOB %" />
                  </div>
                </div>
                <PitchingTable rows={d.pitchers} total={d.team} whose={side} pick={char} onPick={setChar} wide={wide} />
              </section>
            </>
          );
        }}
      </Async>
      {/* The arsenal usually answers first: keep it hidden until the panels above it are in,
          so it doesn't show up and then get pushed down the page. */}
      <div hidden={!settled(stats)}>
        <PitchingSection key={side} query={`side=${side}`} title="Arsenal" pick={char} onPick={setChar} />
      </div>
    </div>
  );
}
