import assert from "node:assert/strict";
import { test } from "node:test";
import { flightArc, type FlightSample } from "./flightArc.ts";

/** The highest logged stop in these files: still in the air, with hang left. */
const HOMER: FlightSample = {
  landing_x: 51.5625,
  landing_y: 39.5771,
  landing_z: 62.3448,
  velocity_x: 0.172879,
  velocity_y: 0.613339,
  velocity_z: 0.500028,
  hang_time: 365,
};

/** A flyout logged a few metres up — a glove, not a hop. */
const FLYOUT: FlightSample = {
  landing_x: 24.2183,
  landing_y: 3.19716,
  landing_z: 31.9704,
  velocity_x: 0.186924,
  velocity_y: 0.371517,
  velocity_z: 0.295186,
  hang_time: 175,
};

/** A ground single. Carry and the logged spot are the same neighbourhood. */
const SINGLE: FlightSample = {
  landing_x: 24.6209,
  landing_y: 0.191692,
  landing_z: 36.0846,
  velocity_x: 0.380178,
  velocity_y: 0.151302,
  velocity_z: 0.586342,
  hang_time: 73,
};

function last<T>(xs: T[]): T {
  return xs[xs.length - 1];
}

test("solid arc ends on the logged point", () => {
  for (const sample of [HOMER, FLYOUT, SINGLE]) {
    const arc = flightArc(sample);
    assert.ok(arc);
    const end = last(arc.solid);
    assert.equal(end.x, sample.landing_x);
    assert.equal(end.y, sample.landing_y);
    assert.equal(end.z, sample.landing_z);
  }
});

test("a homer stays at its logged height and the tail runs the rest of the hang", () => {
  const arc = flightArc(HOMER);
  assert.ok(arc);
  assert.equal(last(arc.solid).y, HOMER.landing_y);
  assert.ok(last(arc.solid).y > 25);
  assert.ok(arc.tail.length > 1);
  assert.equal(arc.tail[0].y, HOMER.landing_y);
  assert.equal(last(arc.tail).y, 0);
  const ground = Math.hypot(last(arc.tail).x, last(arc.tail).z);
  assert.ok(arc.carry != null && Math.abs(ground - arc.carry) < 1e-6);
  assert.ok((arc.remaining ?? 0) > 15);
  const peak = Math.max(...arc.solid.map((p) => p.y));
  assert.ok(peak > 30 && peak < 80);
  assert.ok(arc.solid.every((p) => p.y >= -1));
});

test("a flyout dies at glove height", () => {
  const arc = flightArc(FLYOUT);
  assert.ok(arc);
  assert.equal(last(arc.solid).y, FLYOUT.landing_y);
  assert.ok(last(arc.solid).y > 2 && last(arc.solid).y < 5);
  assert.notEqual(last(arc.solid).y, 0);
  assert.ok(arc.tail.length > 1);
  assert.equal(last(arc.tail).y, 0);
});

test("a ground single ends on the grass with no tail", () => {
  const arc = flightArc(SINGLE);
  assert.ok(arc);
  assert.equal(last(arc.solid).y, SINGLE.landing_y);
  assert.ok(last(arc.solid).y < 0.5);
  assert.equal(arc.tail.length, 0);
  assert.equal(arc.remaining, null);
  const mid = arc.solid[Math.floor(arc.solid.length / 2)];
  assert.ok(mid.y > 1);
});
