import { useEffect, useMemo, useRef, useState } from "react";
import {
  BufferGeometry,
  CircleGeometry,
  Color,
  DoubleSide,
  Float32BufferAttribute,
  Line,
  LineBasicMaterial,
  LineDashedMaterial,
  Mesh,
  MeshBasicMaterial,
  Object3D,
  PerspectiveCamera,
  PlaneGeometry,
  Scene,
  SphereGeometry,
  SRGBColorSpace,
  WebGLRenderer,
} from "three";
import type { Play, SprayPoint } from "../api";
import { feet, halfInning, OUTCOME_LABEL } from "../format";
import { flightArc, GROUND_Y, type FlightArc, type FlightPoint } from "../flightArc";
import { FENCE, groupOf } from "./SprayChart";

/** A retina full-bleed buffer is the cost that matters on a 16 GB Air, not the vertex count. */
const PIXEL_RATIO_CAP = 1.5;
/** CSS pixels. One spray chart in the two-column game page is about 520 × 400. */
const MAX_CSS_W = 560;
const MAX_CSS_H = 440;

/** The game's own points, in metres. The SVG diamond is the 45° stand-in. */
const FIRST = { x: 18.95, z: 19.4 };
const SECOND = { x: 0.1, z: 39 };
const THIRD = { x: SECOND.x - FIRST.x, z: SECOND.z - FIRST.z };
const MOUND_Z = 18.5;

interface Palette {
  panel: string;
  grass: string;
  dirt: string;
  chalk: string;
  out: string;
  you: string;
  opp: string;
  hr: string;
  ink: string;
}

function cssVar(name: string, fallback: string): string {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}

function palette(): Palette {
  return {
    panel: cssVar("--panel", "#fbfdfa"),
    grass: cssVar("--grass", "#d7e8d2"),
    dirt: cssVar("--dirt", "#e7d4ba"),
    chalk: cssVar("--chalk", "#f3f7ef"),
    out: cssVar("--out", "#8a968d"),
    you: cssVar("--you", "#2a78d6"),
    opp: cssVar("--opp", "#eb6834"),
    hr: cssVar("--s3", "#1baf7a"),
    ink: cssVar("--ink-2", "#47604f"),
  };
}

function ballColor(colors: Palette, outcome: string): string {
  const key = groupOf(outcome).key;
  if (key === "HR") return colors.hr;
  if (key === "xbh") return colors.opp;
  if (key === "1B") return colors.you;
  return colors.out;
}

function disposeObj(obj: Object3D) {
  obj.traverse((child) => {
    const mesh = child as Mesh;
    mesh.geometry?.dispose();
    const mat = mesh.material;
    if (Array.isArray(mat)) mat.forEach((m) => m.dispose());
    else mat?.dispose();
  });
}

function polyline(points: FlightPoint[], material: LineBasicMaterial | LineDashedMaterial): Line {
  const geo = new BufferGeometry();
  const arr = new Float32Array(points.length * 3);
  points.forEach((p, i) => {
    arr[i * 3] = p.x;
    arr[i * 3 + 1] = p.y;
    arr[i * 3 + 2] = p.z;
  });
  geo.setAttribute("position", new Float32BufferAttribute(arr, 3));
  const line = new Line(geo, material);
  if (material instanceof LineDashedMaterial) line.computeLineDistances();
  return line;
}

/** Flat fair-territory band at `radius` metres. A ring on the ground, not a wall. */
function fenceRibbon(): BufferGeometry {
  const segments = 48;
  const width = 2.2;
  const y = 0.08;
  const positions: number[] = [];
  const index: number[] = [];
  for (let i = 0; i <= segments; i++) {
    const a = ((-45 + (90 * i) / segments) * Math.PI) / 180;
    const s = Math.sin(a);
    const c = Math.cos(a);
    positions.push((FENCE - width / 2) * s, y, (FENCE - width / 2) * c);
    positions.push((FENCE + width / 2) * s, y, (FENCE + width / 2) * c);
    if (i > 0) {
      const b = (i - 1) * 2;
      index.push(b, b + 1, b + 2, b + 1, b + 3, b + 2);
    }
  }
  const geo = new BufferGeometry();
  geo.setAttribute("position", new Float32BufferAttribute(positions, 3));
  geo.setIndex(index);
  return geo;
}

function disc(radius: number, y: number, color: string, segments = 56): Mesh {
  const geo = new CircleGeometry(radius, segments);
  geo.rotateX(-Math.PI / 2);
  const mesh = new Mesh(geo, new MeshBasicMaterial({ color, toneMapped: false }));
  mesh.position.y = y;
  return mesh;
}

function baseSquare(x: number, z: number, color: string): Mesh {
  const geo = new PlaneGeometry(1.35, 1.35);
  geo.rotateX(-Math.PI / 2);
  const mesh = new Mesh(geo, new MeshBasicMaterial({ color, toneMapped: false }));
  mesh.position.set(x, 0.1, z);
  mesh.rotation.y = Math.PI / 4;
  return mesh;
}

interface FieldMats {
  grass: MeshBasicMaterial;
  dirt: MeshBasicMaterial;
  chalk: MeshBasicMaterial[];
  chalkLines: LineBasicMaterial[];
  ring: MeshBasicMaterial;
}

function chalkLine(color: string): LineBasicMaterial {
  return new LineBasicMaterial({ color, toneMapped: false });
}

function buildField(scene: Scene, colors: Palette): { objects: Object3D[]; mats: FieldMats } {
  const objects: Object3D[] = [];
  const chalkLines: LineBasicMaterial[] = [];
  const chalk: MeshBasicMaterial[] = [];
  const add = (obj: Object3D) => {
    scene.add(obj);
    objects.push(obj);
  };
  const grass = disc(108, 0, colors.grass);
  const dirt = disc(43, 0.03, colors.dirt, 40);
  add(grass);
  add(dirt);
  const y = 0.07;
  const diamondLine = chalkLine(colors.chalk);
  chalkLines.push(diamondLine);
  add(polyline([
    { x: 0, y, z: 0 },
    { x: FIRST.x, y, z: FIRST.z },
    { x: SECOND.x, y, z: SECOND.z },
    { x: THIRD.x, y, z: THIRD.z },
    { x: 0, y, z: 0 },
  ], diamondLine));
  for (const deg of [-45, 45]) {
    const a = (deg * Math.PI) / 180;
    const line = chalkLine(colors.chalk);
    chalkLines.push(line);
    add(polyline([{ x: 0, y, z: 0 }, { x: FENCE * Math.sin(a), y, z: FENCE * Math.cos(a) }], line));
  }
  const moundLine = chalkLine(colors.chalk);
  chalkLines.push(moundLine);
  const mound: FlightPoint[] = [];
  for (let i = 0; i <= 28; i++) {
    const a = (i / 28) * Math.PI * 2;
    mound.push({ x: 2.1 * Math.cos(a), y: 0.08, z: MOUND_Z + 2.1 * Math.sin(a) });
  }
  add(polyline(mound, moundLine));
  for (const spot of [{ x: 0, z: 0 }, FIRST, SECOND, THIRD]) {
    const square = baseSquare(spot.x, spot.z, colors.chalk);
    chalk.push(square.material as MeshBasicMaterial);
    add(square);
  }
  const ring = new MeshBasicMaterial({ color: colors.ink, toneMapped: false, side: DoubleSide });
  add(new Mesh(fenceRibbon(), ring));
  return {
    objects,
    mats: { grass: grass.material as MeshBasicMaterial, dirt: dirt.material as MeshBasicMaterial, chalk, chalkLines, ring },
  };
}

function paint(mats: FieldMats, colors: Palette, scene: Scene) {
  scene.background = new Color(colors.panel);
  mats.grass.color.set(colors.grass);
  mats.dirt.color.set(colors.dirt);
  for (const mat of mats.chalk) mat.color.set(colors.chalk);
  for (const mat of mats.chalkLines) mat.color.set(colors.chalk);
  mats.ring.color.set(colors.ink);
}

function playTitle(play: Play | null): string {
  if (!play) return "One play";
  const what = play.how?.text ?? play.how?.label ?? OUTCOME_LABEL[play.outcome] ?? play.outcome;
  return `${halfInning(play.inning, play.half)} ${play.batter} ${what}`;
}

function stopSentence(play: Play | null, contact: SprayPoint | null, arc: FlightArc | null): string {
  if (!play) return "Pick a ball on a spray chart.";
  if (!contact || !arc || contact.landing_y == null) return "No ball in play on this plate appearance.";
  const peak = contact.max_height != null ? ` Peak ${feet(contact.max_height)}.` : "";
  if (contact.landing_y < GROUND_Y) return `On the grass.${peak}`;
  const outcome = contact.pa_outcome ?? play.outcome;
  if (outcome === "HR") {
    const left = arc.remaining != null && arc.remaining > 0.5 ? ` The hang still had ${feet(arc.remaining)} to run.` : "";
    return `Still ${feet(contact.landing_y)} up when Rio logged it.${peak}${left}`;
  }
  if (outcome === "OUT" || outcome === "SF") return `Died at the glove, ${feet(contact.landing_y)} up.${peak}`;
  return `Called down ${feet(contact.landing_y)} up.${peak}`;
}

/** The play the spray chart or the replay is on, at the height Rio logged. One WebGL canvas. */
export function BallStop({ play, contact }: { play: Play | null; contact: SprayPoint | null }) {
  const frameRef = useRef<HTMLDivElement>(null);
  const contactRef = useRef(contact);
  contactRef.current = contact;
  const api = useRef<{ draw: () => void } | null>(null);
  const [failed, setFailed] = useState(false);
  const arc = useMemo(() => flightArc(contact), [contact]);
  const sentence = stopSentence(play, contact, arc);
  const title = playTitle(play);

  useEffect(() => {
    const frame = frameRef.current;
    if (!frame) return;
    // The canvas is created here, not in JSX, so leaving the route can drop the
    // context. React strict mode reuses a JSX canvas, and a lost context on it
    // cannot be replaced.
    const canvas = document.createElement("canvas");
    canvas.setAttribute("aria-hidden", "true");
    frame.appendChild(canvas);
    let renderer: WebGLRenderer;
    try {
      renderer = new WebGLRenderer({
        canvas,
        antialias: true,
        alpha: false,
        powerPreference: "low-power",
        stencil: false,
      });
    } catch {
      canvas.remove();
      setFailed(true);
      return;
    }
    setFailed(false);
    renderer.outputColorSpace = SRGBColorSpace;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, PIXEL_RATIO_CAP));

    const scene = new Scene();
    const camera = new PerspectiveCamera(52, 1, 0.5, 500);
    // Behind home, a bit to the third-base side, high enough that a ball logged
    // 40 m up still sits in a spray-chart-sized frame with the 92 m ring.
    camera.position.set(-6, 28, -90);
    camera.lookAt(8, 4, 50);

    const colors0 = palette();
    const field = buildField(scene, colors0);
    paint(field.mats, colors0, scene);
    const drawn: Object3D[] = [];

    const clearDrawn = () => {
      for (const obj of drawn) {
        scene.remove(obj);
        disposeObj(obj);
      }
      drawn.length = 0;
    };

    const draw = () => {
      clearDrawn();
      const current = contactRef.current;
      const flight = flightArc(current);
      if (!current || !flight) return;
      const colors = palette();
      const color = ballColor(colors, current.pa_outcome ?? current.outcome ?? "");
      const solid = polyline(flight.solid, new LineBasicMaterial({ color, toneMapped: false }));
      scene.add(solid);
      drawn.push(solid);
      if (flight.tail.length > 1) {
        const tail = polyline(flight.tail, new LineDashedMaterial({
          color, dashSize: 1.5, gapSize: 0.85, toneMapped: false, transparent: true, opacity: 0.8,
        }));
        scene.add(tail);
        drawn.push(tail);
      }
      const end = flight.solid[flight.solid.length - 1];
      const ball = new Mesh(new SphereGeometry(0.9, 14, 10), new MeshBasicMaterial({ color, toneMapped: false }));
      ball.position.set(end.x, end.y, end.z);
      scene.add(ball);
      drawn.push(ball);
      if (end.y >= GROUND_Y) {
        const drop = polyline(
          [{ x: end.x, y: 0.12, z: end.z }, end],
          new LineBasicMaterial({ color, transparent: true, opacity: 0.4, toneMapped: false }),
        );
        scene.add(drop);
        drawn.push(drop);
        const mark = disc(1.35, 0.12, color, 18);
        mark.position.x = end.x;
        mark.position.z = end.z;
        const markMat = mark.material as MeshBasicMaterial;
        markMat.transparent = true;
        markMat.opacity = 0.4;
        scene.add(mark);
        drawn.push(mark);
      }
    };

    const render = () => {
      const w = Math.min(frame.clientWidth, MAX_CSS_W);
      const h = Math.min(frame.clientHeight, MAX_CSS_H);
      if (w < 2 || h < 2) return;
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, PIXEL_RATIO_CAP));
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.render(scene, camera);
    };

    const onTheme = () => {
      const colors = palette();
      paint(field.mats, colors, scene);
      draw();
      render();
    };

    api.current = { draw: () => { draw(); render(); } };
    draw();
    render();

    const ro = new ResizeObserver(() => render());
    ro.observe(frame);
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    mq.addEventListener("change", onTheme);
    const obs = new MutationObserver(onTheme);
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

    return () => {
      api.current = null;
      ro.disconnect();
      mq.removeEventListener("change", onTheme);
      obs.disconnect();
      clearDrawn();
      for (const obj of field.objects) {
        scene.remove(obj);
        disposeObj(obj);
      }
      renderer.dispose();
      renderer.forceContextLoss();
      canvas.remove();
    };
  }, []);

  useEffect(() => {
    api.current?.draw();
  }, [contact]);

  const tailNote = arc && arc.tail.length > 0 ? " The dashed tail is the hang that never reached the grass." : "";

  return (
    <figure className="ball-stop">
      <div className="ball-stop-layout">
        <div className="ball-stop-frame" ref={frameRef}>
          {failed && <p className="stop-note stop-fallback">This picture needs WebGL.</p>}
        </div>
        <figcaption>
          <p className="stop-title">{title}</p>
          <p className="stop-sentence">{sentence}</p>
          <p className="stop-note">
            The ring on the ground is 92 m, a stand-in wall, not this park&apos;s fence.{tailNote}
          </p>
        </figcaption>
      </div>
    </figure>
  );
}
