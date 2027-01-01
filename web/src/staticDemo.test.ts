import assert from "node:assert/strict";
import { test } from "node:test";
import { demoKey, filterDemoGames } from "./staticDemo.ts";

test("query keys normalize parameter order and encoded characters", () => {
  assert.equal(demoKey("/api/characters/Toad(R)", new URLSearchParams("side=mine")),
    '["/api/characters/Toad(R)",[["side","mine"]]]');
  assert.equal(demoKey("/api/pitching", new URLSearchParams("game=1&char=Bowser%20Jr&team=away")),
    '["/api/pitching",[["char","Bowser Jr"],["game","1"],["team","away"]]]');
});
test("filters combine and preserve order, with inclusive dates", () => {
  const games = [
    { date: "2000-01-03T12:00", stadium: "A", away_player: "CPU", home_player: "Demo Team" },
    { date: "2000-01-02T00:00", stadium: "A", away_player: "Demo Team", home_player: "CPU" },
    { date: "2000-01-02T12:00", stadium: "B", away_player: "CPU", home_player: "Demo Team" },
    { date: "2000-01-01T12:00", stadium: "A", away_player: "Practice Squad", home_player: "Demo Team" },
  ];
  assert.deepEqual(filterDemoGames(games, new URLSearchParams("vs=CPU&stadium=A&since=2000-01-02&until=2000-01-03")), games.slice(0, 2));
  assert.deepEqual(filterDemoGames(games, new URLSearchParams("until=1999-12-31")), []);
});
