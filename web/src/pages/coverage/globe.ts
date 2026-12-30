// A small, slowly turning globe made of dots, drawn on a canvas. Countries that
// have hosted events get an orange ball, larger for more events. National
// leagues get a bright blue dot with a white ring. Drag to turn it.
//
// The land outlines are in globe-map.ts.
//
// Speed: it draws only while it is on screen, and stands still for people who
// ask for less motion.

import { lessMotion } from "@/lib/motion";
import { CASPIAN, HOSTS, LAND, type LonLat } from "./globe-map";

const DOTS = 4200; // Over the whole sphere; about a quarter of them are land.
const TURN_SECONDS = 70;
const TILT = (20 * Math.PI) / 180;
const START_LON = 60; // Europe, Africa and Asia face you first: most events are there.
const RADIANS = Math.PI / 180;

function inside(lon: number, lat: number, shape: readonly LonLat[]): boolean {
  let hit = false;
  let previous = shape[shape.length - 1];
  for (const point of shape) {
    if (previous) {
      const [x1, y1] = point;
      const [x2, y2] = previous;
      if (y1 > lat !== y2 > lat && lon < ((x2 - x1) * (lat - y1)) / (y2 - y1) + x1) hit = !hit;
    }
    previous = point;
  }
  return hit;
}

/** Is the point near this shape at all? Much quicker than inside(), and true for few shapes. */
function boxTest(shape: readonly LonLat[]): (lon: number, lat: number) => boolean {
  const lons = shape.map(([lon]) => lon);
  const lats = shape.map(([, lat]) => lat);
  const [west, east, south, north] = [Math.min(...lons), Math.max(...lons), Math.min(...lats), Math.max(...lats)];
  return (lon, lat) => lon >= west && lon <= east && lat >= south && lat <= north;
}

type Vec = readonly [number, number, number];

function toVec(lat: number, lon: number): Vec {
  const ring = Math.cos(lat * RADIANS);
  return [ring * Math.sin(lon * RADIANS), Math.sin(lat * RADIANS), ring * Math.cos(lon * RADIANS)];
}

/** Dots spread evenly over the sphere (a Fibonacci spiral), land only. */
function landDots(): Vec[] {
  const land = LAND.map((shape) => ({ shape, near: boxTest(shape) }));
  const golden = 180 * (3 - Math.sqrt(5));
  const dots: Vec[] = [];
  for (let i = 0; i < DOTS; i++) {
    const lat = Math.asin(1 - (2 * (i + 0.5)) / DOTS) / RADIANS;
    const lon = ((i * golden) % 360) - 180;
    if (land.some(({ shape, near }) => near(lon, lat) && inside(lon, lat, shape)) && !inside(lon, lat, CASPIAN))
      dots.push(toVec(lat, lon));
  }
  return dots;
}

/**
 * eventsByIso: how many events each host country had, by flagcdn code.
 * leagues: [latitude, longitude] of each national league.
 */
export function createGlobe(
  eventsByIso: ReadonlyMap<string, number>,
  leagues: readonly (readonly [number, number])[],
  label: string,
): HTMLCanvasElement {
  const canvas = document.createElement("canvas");
  canvas.className = "globe";
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", label);
  const context = canvas.getContext("2d");
  if (!context) return canvas;
  const ctx = context;

  const land = landDots();
  const hosts = [...eventsByIso].flatMap(([iso, events]) => {
    const place = HOSTS[iso];
    return place ? [{ at: toVec(place[0], place[1]), size: 2.4 + Math.sqrt(events) * 0.6 }] : [];
  });
  const leagueDots = leagues.map(([lat, lon]) => toVec(lat, lon));
  const calm = lessMotion();
  let turn = -START_LON * RADIANS;
  let size = 0;

  function draw(): void {
    if (size === 0) return;
    const scale = size / 280; // Dot sizes are chosen for a 280px globe.
    const r = size * 0.475;
    const c = size / 2;
    const sin = Math.sin(turn);
    const cos = Math.cos(turn);
    const sinT = Math.sin(TILT);
    const cosT = Math.cos(TILT);
    /** Turn, then tilt towards the viewer. z above 0 faces you. */
    const place = ([x, y, z]: Vec): Vec => {
      const x1 = x * cos + z * sin;
      const z1 = z * cos - x * sin;
      return [x1, y * cosT - z1 * sinT, y * sinT + z1 * cosT];
    };
    ctx.clearRect(0, 0, size, size);

    const sea = ctx.createRadialGradient(c - r * 0.35, c - r * 0.45, r * 0.1, c, c, r);
    sea.addColorStop(0, "#6b3fd1");
    sea.addColorStop(0.55, "#3b1d80");
    sea.addColorStop(1, "#1d0d45");
    ctx.fillStyle = sea;
    ctx.beginPath();
    ctx.arc(c, c, r, 0, Math.PI * 2);
    ctx.fill();

    // Land, in three steps of brightness: dimmer near the edge.
    const bands = [new Path2D(), new Path2D(), new Path2D()];
    for (const dot of land) {
      const [x, y, z] = place(dot);
      if (z <= 0.04) continue;
      const radius = (0.9 + z) * scale;
      const px = c + x * r;
      const py = c - y * r;
      const band = bands[z > 0.66 ? 2 : z > 0.33 ? 1 : 0];
      band?.moveTo(px + radius, py);
      band?.arc(px, py, radius, 0, Math.PI * 2);
    }
    ["rgba(205, 190, 255, 0.35)", "rgba(214, 202, 255, 0.65)", "rgba(232, 224, 255, 0.9)"].forEach((colour, i) => {
      const band = bands[i];
      if (!band) return;
      ctx.fillStyle = colour;
      ctx.fill(band);
    });

    for (const host of hosts) {
      const [x, y, z] = place(host.at);
      if (z <= 0.05) continue;
      const px = c + x * r;
      const py = c - y * r;
      const radius = host.size * scale * (0.6 + 0.4 * z);
      ctx.globalAlpha = Math.min(1, z * 3);
      ctx.fillStyle = "rgba(255, 138, 31, 0.28)";
      ctx.beginPath();
      ctx.arc(px, py, radius * 2.1, 0, Math.PI * 2);
      ctx.fill();
      const ball = ctx.createRadialGradient(px - radius * 0.35, py - radius * 0.4, 0, px, py, radius);
      ball.addColorStop(0, "#ffe2c2");
      ball.addColorStop(0.5, "#ff8a1f");
      ball.addColorStop(1, "#c95c00");
      ctx.fillStyle = ball;
      ctx.beginPath();
      ctx.arc(px, py, radius, 0, Math.PI * 2);
      ctx.fill();
    }
    for (const league of leagueDots) {
      const [x, y, z] = place(league);
      if (z <= 0.05) continue;
      ctx.globalAlpha = Math.min(1, z * 3);
      ctx.fillStyle = "#12a5ff"; // Same blue as .key-league in coverage.css.
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = 2 * scale;
      ctx.beginPath();
      ctx.arc(c + x * r, c - y * r, 5.5 * scale, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
    }
    ctx.globalAlpha = 1;
  }

  // ---------- Turning ----------

  let frame = 0;
  let last = 0;
  let onScreen = false;
  let dragX: number | null = null;

  function step(now: number): void {
    // After a pause, carry on from where it stopped instead of jumping.
    const seconds = Math.min((now - last) / 1000, 0.1);
    last = now;
    if (dragX === null) turn -= (seconds / TURN_SECONDS) * Math.PI * 2;
    draw();
    frame = requestAnimationFrame(step);
  }
  function update(): void {
    cancelAnimationFrame(frame);
    if (onScreen && !calm.matches) {
      last = performance.now();
      frame = requestAnimationFrame(step);
    } else {
      draw();
    }
  }
  calm.addEventListener("change", update);
  new IntersectionObserver((entries) => {
    onScreen = entries.at(-1)?.isIntersecting ?? false;
    update();
  }).observe(canvas);
  new ResizeObserver(() => {
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    size = canvas.clientWidth;
    canvas.width = Math.round(size * ratio);
    canvas.height = Math.round(size * ratio);
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    draw();
  }).observe(canvas);

  canvas.addEventListener("pointerdown", (event) => {
    dragX = event.clientX;
    canvas.setPointerCapture(event.pointerId);
  });
  canvas.addEventListener("pointermove", (event) => {
    if (dragX === null) return;
    turn += (event.clientX - dragX) / (size * 0.475);
    dragX = event.clientX;
    if (calm.matches) draw();
  });
  const drop = (): void => {
    dragX = null;
  };
  canvas.addEventListener("pointerup", drop);
  canvas.addEventListener("pointercancel", drop);

  return canvas;
}
