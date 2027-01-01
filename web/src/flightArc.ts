/**
 * One batted ball, drawn from the logged velocity with the game's drag
 * (0.996 per frame, the same constant `fences.carry` uses). The curve is a
 * drawing guide: the last solid vertex is the logged (landing_x, landing_y,
 * landing_z), so a homer stays where the stands caught it and a flyout dies
 * at glove height. A dashed tail, when there is one, is the rest of the hang
 * down to where that carry would have met the ground. No physics engine.
 */

/** Metres. A landing below this is on the grass (fences.GROUND_Y). */
export const GROUND_Y = 0.5;

const DRAG = 0.996;
/** The longest hang in these files is 378 frames. Subsample it. */
const ARC_SAMPLES = 49;
const TAIL_SAMPLES = 17;
/** Metres of unused hang before a tail is worth drawing. */
const TAIL_MIN = 1;

export interface FlightPoint {
  x: number;
  y: number;
  z: number;
}

export interface FlightSample {
  landing_x?: number | null;
  landing_y?: number | null;
  landing_z?: number | null;
  velocity_x?: number | null;
  velocity_y?: number | null;
  velocity_z?: number | null;
  hang_time?: number | null;
}

export interface FlightArc {
  /** From the plate to the logged stop. The last point is that stop. */
  solid: FlightPoint[];
  /** From the logged stop down to the ground. Empty when the ball already ended there. */
  tail: FlightPoint[];
  /** Horizontal metres from the logged stop to the carry point. Null without a tail. */
  remaining: number | null;
  /** How far the hang would have gone, in metres. Null when velocity or hang is missing. */
  carry: number | null;
}

/** DRAG * (1 - DRAG^t) / (1 - DRAG): the closed form fences.carry sums. */
function dragSum(t: number): number {
  if (t <= 0) return 0;
  return (DRAG * (1 - DRAG ** t)) / (1 - DRAG);
}

function yAt(vy: number, g: number, t: number): number {
  if (t <= 0) return 0;
  const pulled = (DRAG * (1 - DRAG ** t)) / (1 - DRAG);
  return vy * pulled + (g / (1 - DRAG)) * (t - pulled);
}

/** The acceleration that puts this hang back on the ground. One number, from the logged frames. */
function gravity(vy: number, hang: number): number {
  const pulled = (DRAG * (1 - DRAG ** hang)) / (1 - DRAG);
  const den = hang - pulled;
  if (!Number.isFinite(den) || Math.abs(den) < 1e-9) return 0;
  // (1 - DRAG) because position sums the velocity, and G is applied inside that sum.
  return -(vy * pulled * (1 - DRAG)) / den;
}

/** Frame when the drag integral has covered `dist` metres. Null if the hang never gets there. */
function frameAt(speed: number, dist: number): number | null {
  if (dist <= 0) return 0;
  if (speed <= 0) return null;
  const inner = 1 - (dist * (1 - DRAG)) / (speed * DRAG);
  if (inner <= 0) return null;
  const t = Math.log(inner) / Math.log(DRAG);
  return t >= 0 ? t : 0;
}

export function flightArc(c: FlightSample | null | undefined): FlightArc | null {
  const lx = c?.landing_x;
  const ly = c?.landing_y;
  const lz = c?.landing_z;
  if (lx == null || ly == null || lz == null) return null;
  if (![lx, ly, lz].every(Number.isFinite)) return null;

  const logged: FlightPoint = { x: lx, y: ly, z: lz };
  const vx = c?.velocity_x;
  const vy = c?.velocity_y;
  const vz = c?.velocity_z;
  const hang = c?.hang_time;
  const speed = vx != null && vz != null ? Math.hypot(vx, vz) : 0;
  const canGuide = speed > 0 && vy != null && hang != null && hang > 1 && Number.isFinite(vy) && Number.isFinite(hang);

  if (!canGuide) {
    return { solid: [{ x: 0, y: 0, z: 0 }, logged], tail: [], remaining: null, carry: null };
  }

  const carry = speed * dragSum(hang);
  const impact = Math.hypot(lx, lz);
  let tStop = frameAt(speed, Math.min(impact, carry));
  if (tStop == null || tStop > hang) tStop = hang;
  const g = gravity(vy, hang);
  const yStop = yAt(vy, g, tStop);
  const hStop = speed * dragSum(tStop);
  const remaining = carry - impact;
  const tailOn = ly >= GROUND_Y && remaining > TAIL_MIN && tStop < hang - 0.5 && impact > 0.5;

  const solid: FlightPoint[] = [];
  for (let i = 0; i < ARC_SAMPLES; i++) {
    const u = i / (ARC_SAMPLES - 1);
    const t = tStop * u;
    const h = speed * dragSum(t);
    const f = hStop > 1e-6 ? h / hStop : u;
    const yPhys = yAt(vy, g, t);
    // Leave the plate at 0 and arrive on the logged height. The fraction follows the drag curve.
    const y = yPhys + (ly - yStop) * f;
    solid.push({ x: lx * f, y, z: lz * f });
  }
  solid[solid.length - 1] = logged;

  const tail: FlightPoint[] = [];
  if (tailOn) {
    const yEnd = yAt(vy, g, hang);
    const drop = yStop - yEnd;
    for (let i = 0; i < TAIL_SAMPLES; i++) {
      const s = i / (TAIL_SAMPLES - 1);
      const t = tStop + (hang - tStop) * s;
      const y = Math.abs(drop) > 1e-6 ? (ly * (yAt(vy, g, t) - yEnd)) / drop : ly * (1 - s);
      const dist = impact + remaining * s;
      tail.push({ x: (lx / impact) * dist, y: Math.max(0, y), z: (lz / impact) * dist });
    }
    tail[0] = logged;
    tail[tail.length - 1] = { x: (lx / impact) * carry, y: 0, z: (lz / impact) * carry };
  }

  return { solid, tail, remaining: tail.length ? remaining : null, carry };
}
