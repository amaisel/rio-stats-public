import { useCallback, useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useApi, type GameContext, type GameDetail, type GameSummary, type Side } from "../api";
import { BallStop } from "../components/BallStop";
import { Defense } from "../components/Defense";
import { BoxScore, WpaLeaders } from "../components/GameParts";
import { Mound } from "../components/Mound";
import { PitchingSection } from "../components/Pitching";
import { PlayByPlay } from "../components/PlayByPlay";
import { Scorecard } from "../components/Scorecard";
import { Scoreboard } from "../components/Scoreboard";
import { SprayChart } from "../components/SprayChart";
import { OddsPanel } from "../components/Odds";
import { GameReplay } from "../components/Replay";
import { GameStoryPanel } from "../components/Story";
import { Async } from "../components/Status";
import { WpChart } from "../components/WpChart";
import { shortDate } from "../format";

export const TABS = [
  { key: "recap", label: "Recap" },
  { key: "plays", label: "Plays" },
  { key: "box", label: "Box score" },
  { key: "spray", label: "Spray" },
] as const;
type Tab = (typeof TABS)[number]["key"];

function parseTab(v: string | null): Tab {
  return TABS.some((t) => t.key === v) ? (v as Tab) : "recap";
}

function resultWord(g: GameSummary) {
  return g.result === "W" ? "W" : g.result === "L" ? "L" : g.result === "T" ? "T" : "";
}

function Chevron({ dir }: { dir: "prev" | "next" }) {
  return (
    <svg className="nb-arrow" width="14" height="22" viewBox="0 0 14 22" aria-hidden="true">
      <path d={dir === "prev" ? "M12 2 L3 11 L12 20" : "M2 2 L11 11 L2 20"} fill="none" stroke="currentColor" strokeWidth="3.5" />
    </svg>
  );
}

function Neighbor({ game, dir }: { game: GameSummary | undefined; dir: "prev" | "next" }) {
  if (!game) return <span className={`nb nb-${dir} nb-none`}>{dir === "prev" ? "First game" : "Latest game"}</span>;
  const score = game.my_score != null ? `${game.my_score}–${game.opp_score}` : `${game.away_score}–${game.home_score}`;
  return (
    <Link to={`/games/${game.game_id}`} className={`nb nb-${dir}`} rel={dir}>
      {dir === "prev" && <Chevron dir="prev" />}
      <span className="nb-text">
        <span className="nb-label">{dir === "prev" ? "Previous game" : "Next game"}</span>
        <span className="nb-game">
          <span className={`nb-result r-${game.result ?? "none"}`}>{resultWord(game)}</span> {score} {game.date ? shortDate(game.date) : ""}
        </span>
      </span>
      {dir === "next" && <Chevron dir="next" />}
    </Link>
  );
}

/** Where this game sits: the games either side of it, and its night. */
function GameStrip({ id, context }: { id: number; context: GameContext | null }) {
  const games = useApi<GameSummary[]>("/api/games").data ?? [];
  // /api/games is newest first.
  const i = games.findIndex((g) => g.game_id === id);
  const older = i >= 0 ? games[i + 1] : undefined;
  const newer = i > 0 ? games[i - 1] : undefined;
  const nr = context?.night_record;
  return (
    <nav className="game-strip" aria-label="Other games">
      <Neighbor game={older} dir="prev" />
      <div className="night">
        {context ? (
          <>
            <Link to={`/games?night=${encodeURIComponent(context.night)}`} className="night-name">{context.night_label}</Link>
            <span className="night-sub">
              Game {context.game_number} of {context.night_games} that night
              {nr && context.night_games > 1 ? `, ${nr.W}–${nr.L}${nr.T ? `–${nr.T}` : ""}` : ""}
            </span>
          </>
        ) : <Link to="/games" className="night-name">All games</Link>}
      </div>
      <Neighbor game={newer} dir="next" />
    </nav>
  );
}

export function Game() {
  const { id } = useParams();
  const [params, setParams] = useSearchParams();
  const tab = parseTab(params.get("tab"));
  const state = useApi<GameDetail>(`/api/games/${id}`);
  const context = useApi<GameContext>(`/api/games/${id}/context`);
  const [selectedEvent, setSelectedEvent] = useState<number | null>(null);
  // Asking to watch a play animates it in the replay and scrolls there; selecting a
  // play (chart, list, spray chart) only keeps the replay in step.
  const [watch, setWatch] = useState<{ ev: number; n: number } | null>(null);
  const watchPlay = (ev: number) => setWatch((w) => ({ ev, n: (w?.n ?? 0) + 1 }));
  const [reel, setReel] = useState<{ n: number } | null>(null);
  const playReel = () => setReel((r) => ({ n: (r?.n ?? 0) + 1 }));
  // The replay's current plate appearance, so "Where it stopped" follows the scrubber as well as the spray chart.
  const [shownEvent, setShownEvent] = useState<number | null>(null);
  const showPlay = useCallback((ev: number) => {
    setShownEvent((cur) => (cur === ev ? cur : ev));
  }, []);
  useEffect(() => { setSelectedEvent(null); setWatch(null); setReel(null); setShownEvent(null); }, [id]);
  // A replay that mounts on another tab shouldn't replay the last request.
  useEffect(() => { setWatch(null); setReel(null); }, [tab]);
  const toggle = (ev: number) => setSelectedEvent((cur) => (cur === ev ? null : ev));
  const setTab = (t: Tab) => {
    const next = new URLSearchParams(params);
    if (t === "recap") next.delete("tab"); else next.set("tab", t);
    setParams(next, { replace: true });
  };

  return (
    <div className="stack">
      <GameStrip id={Number(id)} context={context.data} />
      <Async state={state}>
        {(d) => {
          const sides: Side[] = d.game.my_side === "home" ? ["home", "away"] : ["away", "home"];
          const stopped = selectedEvent ?? shownEvent;
          const replay = <GameReplay detail={d} selectedEvent={selectedEvent} watch={watch} reel={reel} onShowEvent={showPlay} />;
          return (
            <div className="stack" key={id}>
              <Scoreboard detail={d} headline={d.story.headline}>
                <div className="tabs" role="tablist" aria-label="Game sections">
                  {TABS.map((t) => (
                    <button key={t.key} role="tab" id={`tab-${t.key}`} aria-selected={tab === t.key}
                            aria-controls="game-panel" onClick={() => setTab(t.key)}>
                      <span>{t.label}</span>
                    </button>
                  ))}
                </div>
              </Scoreboard>

              <div className="stack" id="game-panel" role="tabpanel" aria-labelledby={`tab-${tab}`}>
                {tab === "recap" && (
                  <>
                    <GameStoryPanel detail={d} context={context.data} onSelectEvent={watchPlay} onPlayReel={playReel} showHeadline={false} />
                    {replay}
                    {/* The biggest swings are the key moments above; the chart marks them too. */}
                    <section className="panel">
                      <div className="panel-head">
                        <h2>Momentum</h2>
                        <span className="note">click the chart to find that play</span>
                      </div>
                      <WpChart detail={d} selectedEvent={selectedEvent} onSelectEvent={toggle} />
                    </section>
                    <Defense detail={d} onWatch={watchPlay} />
                    <p className="next-up">
                      Every pitch is under <button className="link-button" onClick={() => setTab("plays")}>Plays</button>,
                      and each team's line under <button className="link-button" onClick={() => setTab("box")}>Box score</button>.
                    </p>
                  </>
                )}

                {tab === "plays" && (
                  <>
                    {replay}
                    <OddsPanel detail={d} selectedEvent={selectedEvent} onWatch={watchPlay} />
                    <PlayByPlay detail={d} selectedEvent={selectedEvent} onSelectEvent={toggle} onWatch={watchPlay} />
                  </>
                )}

                {tab === "box" && (
                  <>
                    <div className="grid grid-2">
                      {sides.map((s) => (
                        <section className="panel" key={s}>
                          <div className="panel-head">
                            <h2>{d.linescore[s].player}{d.game.my_side === s ? " (you)" : ""}</h2>
                            <span className="note">★ captain</span>
                          </div>
                          <BoxScore detail={d} side={s} />
                        </section>
                      ))}
                    </div>
                    <section className="panel">
                      <div className="panel-head">
                        <h2>Win probability added</h2>
                        <span className="note">batters and runners +, pitchers − all they allowed</span>
                      </div>
                      <WpaLeaders detail={d} />
                    </section>
                    <Defense detail={d} view="fielders" />
                    <Scorecard detail={d} selectedEvent={selectedEvent} onSelectEvent={toggle} />
                    <PitchingSection key={d.game.game_id} query={`game=${d.game.game_id}`} title="Pitching" />
                    <Mound detail={d} />
                  </>
                )}

                {tab === "spray" && (
                  <>
                    <div className="grid grid-2">
                      {sides.map((s) => (
                        <section className="panel" key={s}>
                          <div className="panel-head"><h2>Balls in play: {d.linescore[s].player}</h2><span className="note">click a ball to see where it stopped</span></div>
                          <SprayChart
                            points={d.contacts.filter((c) => c.batting_team === s)}
                            fence={d.fence}
                            selectedEvent={selectedEvent}
                            onSelectEvent={toggle}
                          />
                        </section>
                      ))}
                    </div>
                    <section className="panel">
                      <div className="panel-head">
                        <h2>Where it stopped</h2>
                        <span className="note">the ball you picked on a spray chart</span>
                      </div>
                      <BallStop
                        play={stopped == null ? null : d.plays.find((p) => p.event_num === stopped) ?? null}
                        contact={stopped == null ? null : d.contacts.find((c) => c.event_num === stopped) ?? null}
                      />
                    </section>
                  </>
                )}
              </div>
            </div>
          );
        }}
      </Async>
    </div>
  );
}
