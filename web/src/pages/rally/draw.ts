// Draws the table, the net and the ball, with the colours of the link preview picture
// (design/share-image.html). They are the same in both themes, because the picture is.

import { type Camera, project, scaleAt, uprightness } from "./camera";
import { BALL, NET, TABLE, type Vec } from "./physics";
import { pointOn, type Turn } from "./turn";

const LINE = "#fbfaf7";
const SEAM = "rgba(122, 48, 0, 0.5)";
const MARK = "rgba(74, 26, 0, 0.72)";

export interface Scene {
  /** Nothing while there is no ball yet. */
  position: Vec | undefined;
  /** From 0 to 1, for a ball that appears. */
  seen: number;
  turn: Turn;
  /** Where the ball was just before, the newest first. */
  trail: readonly Vec[];
}

type Point = { x: number; y: number };

export class Stage {
  private readonly context: CanvasRenderingContext2D;

  constructor(private readonly canvas: HTMLCanvasElement) {
    this.context = canvas.getContext("2d") as CanvasRenderingContext2D;
  }

  resize({ width, height }: Camera): void {
    // More than 3 pixels per pixel cannot be seen, and costs time.
    const sharpness = Math.min(window.devicePixelRatio || 1, 3);
    this.canvas.width = Math.round(width * sharpness);
    this.canvas.height = Math.round(height * sharpness);
    this.context.setTransform(sharpness, 0, 0, sharpness, 0, 0);
  }

  draw(camera: Camera, { position, seen, turn, trail }: Scene): void {
    const { context } = this;
    context.clearRect(0, 0, camera.width, camera.height);
    if (!position) {
      drawFrame(context, camera);
      drawTable(context, camera);
      drawNet(context, camera);
      return;
    }
    const ball = (): void => {
      context.globalAlpha = Math.max(seen, 0);
      drawTrail(context, camera, trail);
      drawBall(context, camera, position, turn);
      context.globalAlpha = 1;
    };

    // From far to near. Past the end and below the table top, the table hides the ball.
    const fallen = position.y > TABLE.length && position.z < 0;
    const beyondNet = position.y > NET.y;
    if (fallen) ball();
    drawFrame(context, camera);
    drawTable(context, camera);
    if (!fallen) drawShadow(context, camera, position);
    if (beyondNet && !fallen) ball();
    drawNet(context, camera);
    if (!beyondNet) ball();
  }
}

// ---------- The table and the net ----------

const SIDE = TABLE.width / 2;

const flat = (camera: Camera, x: number, y: number): Point => project(camera, { x, y, z: 0 });

function shape(context: CanvasRenderingContext2D, points: Point[]): void {
  context.beginPath();
  for (const { x, y } of points) context.lineTo(x, y);
  context.closePath();
}

/** The playing surface is 76 cm above the floor. */
const FLOOR = -0.76;
const WHEEL = 0.1;
/** Where the legs stand: this far from the middle, and these distances from the near edge. */
const LEGS = { side: 0.56, rows: [2.2, 0.54] };

/** The legs with their wheels. In its place only their upper ends are in the picture. */
function drawFrame(context: CanvasRenderingContext2D, camera: Camera): void {
  for (const y of LEGS.rows) {
    const scale = scaleAt(camera, y);
    const at = (x: number, z: number): Point => project(camera, { x, y, z });
    const thick = 0.04 * scale;
    context.fillStyle = "#33264f";
    const bar = at(-LEGS.side, -0.5);
    context.fillRect(bar.x, bar.y, 2 * LEGS.side * scale, thick * 0.8);
    for (const x of [-LEGS.side, LEGS.side]) {
      const top = at(x, 0);
      const wheel = at(x, FLOOR + WHEEL);
      const floor = at(x, FLOOR);
      // A soft shadow where the wheel stands.
      context.fillStyle = "rgba(4, 2, 8, 0.45)";
      context.beginPath();
      context.ellipse(floor.x, floor.y, 0.09 * scale, 0.02 * scale, 0, 0, 2 * Math.PI);
      context.fill();
      context.fillStyle = "#33264f";
      context.fillRect(top.x - thick / 2, top.y, thick, wheel.y - top.y + 0.03 * scale);
      // The wheels roll towards us, so we see them from the front.
      context.fillStyle = "#0b0712";
      context.beginPath();
      context.roundRect(floor.x - 0.022 * scale, floor.y - WHEEL * scale, 0.044 * scale, WHEEL * scale, 0.02 * scale);
      context.fill();
      context.strokeStyle = "#6d5b94";
      context.lineWidth = Math.max(0.006 * scale, 0.5);
      context.stroke();
    }
  }
}

function drawTable(context: CanvasRenderingContext2D, camera: Camera): void {
  const area = (x1: number, y1: number, x2: number, y2: number): Point[] => [
    flat(camera, x1, y1),
    flat(camera, x1, y2),
    flat(camera, x2, y2),
    flat(camera, x2, y1),
  ];
  const near = flat(camera, -SIDE, 0);
  const far = flat(camera, 0, TABLE.length);

  // The front of the table top.
  context.fillStyle = "#1a0d38";
  context.fillRect(near.x, near.y - 1, camera.width - 2 * near.x, TABLE.thick * scaleAt(camera, 0) + 1);

  const top = context.createLinearGradient(0, far.y, 0, near.y);
  top.addColorStop(0, "#241150");
  top.addColorStop(1, "#3a1d78");
  context.fillStyle = top;
  shape(context, area(-SIDE, 0, SIDE, TABLE.length));
  context.fill();

  // The lines lie on the table, so they get thinner with the distance.
  const line = 0.013;
  context.fillStyle = LINE;
  const lines: [number, number, number, number][] = [
    [-SIDE, 0, line - SIDE, TABLE.length],
    [SIDE - line, 0, SIDE, TABLE.length],
    [-SIDE, 0, SIDE, line],
    [-SIDE, TABLE.length - 3 * line, SIDE, TABLE.length],
    [-line / 3, 0, line / 3, TABLE.length],
  ];
  for (const [x1, y1, x2, y2] of lines) {
    shape(context, area(x1, y1, x2, y2));
    context.fill();
  }
}

const NET_SIDE = SIDE + NET.overhang;

function drawNet(context: CanvasRenderingContext2D, camera: Camera): void {
  const scale = scaleAt(camera, NET.y);
  const { x: left, y: bottom } = project(camera, { x: -NET_SIDE, y: NET.y, z: 0 });
  const { y: top } = project(camera, { x: 0, y: NET.y, z: NET.height });
  const width = 2 * NET_SIDE * scale;
  const height = bottom - top;

  context.fillStyle = "rgba(13, 10, 18, 0.6)";
  context.fillRect(left, top, width, height);

  // Mesh. On a small screen the holes are bigger than in real life, else it is one gray band.
  const hole = Math.max(0.0175 * scale, 4.5);
  context.beginPath();
  const columns = Math.round(width / hole);
  for (let i = 1; i < columns; i++) {
    const x = left + (width * i) / columns;
    context.moveTo(x, top);
    context.lineTo(x, bottom);
  }
  const rows = Math.round(height / hole);
  for (let i = 1; i <= rows; i++) {
    const y = top + (height * i) / rows;
    context.moveTo(left, y);
    context.lineTo(left + width, y);
  }
  context.strokeStyle = "rgba(255, 255, 255, 0.36)";
  context.lineWidth = Math.min(Math.max(hole * 0.15, 0.7), 1.6);
  context.stroke();

  const tape = Math.max(0.0165 * scale, 3);
  const post = Math.max(0.017 * scale, 3.5);
  context.fillStyle = "#4a3c63";
  for (const x of [left - post, left + width]) {
    context.beginPath();
    context.roundRect(x, top - tape * 0.4, post, height + tape * 1.4, post / 3);
    context.fill();
  }
  context.fillStyle = LINE;
  context.beginPath();
  context.roundRect(left - post * 0.4, top, width + post * 0.8, tape, tape / 5);
  context.fill();
}

// ---------- The ball ----------

/** The middle of the drawn ball. It stands on the point where the true ball touches the table. */
function middle(camera: Camera, { x, y, z }: Vec): Point & { size: number } {
  const size = camera.ball * scaleAt(camera, y);
  const lowest = project(camera, { x, y, z: z - BALL.radius });
  // Seen from higher up, less of the ball is above that point.
  return { x: lowest.x, y: lowest.y - size * uprightness(camera, y), size };
}

export function ballOnScreen(camera: Camera, position: Vec): Point & { size: number } {
  return middle(camera, position);
}

/** Straight under the ball. The higher the ball, the wider and fainter. */
function drawShadow(context: CanvasRenderingContext2D, camera: Camera, position: Vec): void {
  const height = Math.max(position.z - BALL.radius, 0);
  const at = flat(camera, position.x, position.y);
  const wide = camera.ball * scaleAt(camera, position.y) * (1.25 + 1.6 * height);
  const slope = Math.sqrt(1 - uprightness(camera, position.y) ** 2);
  context.save();
  shape(context, [
    flat(camera, -SIDE, 0),
    flat(camera, -SIDE, TABLE.length),
    flat(camera, SIDE, TABLE.length),
    flat(camera, SIDE, 0),
  ]);
  context.clip();
  context.translate(at.x, at.y);
  context.scale(wide, wide * Math.max(slope, 0.2));
  const dark = 0.78 / (1 + 2.4 * height);
  const soft = context.createRadialGradient(0, 0, 0, 0, 0, 1);
  soft.addColorStop(0, `rgba(8, 5, 14, ${dark})`);
  soft.addColorStop(Math.max(0.62 - height, 0.2), `rgba(8, 5, 14, ${dark * 0.75})`);
  soft.addColorStop(1, "rgba(8, 5, 14, 0)");
  context.fillStyle = soft;
  context.fillRect(-1, -1, 2, 2);
  context.restore();
}

/** A short, faint streak that gets thinner and fainter towards its end. */
function drawTrail(context: CanvasRenderingContext2D, camera: Camera, trail: readonly Vec[]): void {
  trail.forEach((past, i) => {
    const left = 1 - i / trail.length;
    const { x, y, size } = middle(camera, past);
    context.beginPath();
    context.arc(x, y, size * (0.4 + 0.5 * left), 0, 2 * Math.PI);
    context.fillStyle = `rgba(255, 150, 60, ${0.1 * left})`;
    context.fill();
  });
}

/** Three printed dots, beside the seam. */
const DOTS = [-0.3, 0, 0.3].map((side) => {
  const size = Math.hypot(side, 0.62, 0.78);
  return { x: side / size, y: -0.78 / size, z: -0.62 / size };
});

function drawBall(context: CanvasRenderingContext2D, camera: Camera, position: Vec, turn: Turn): void {
  const { x, y, size } = middle(camera, position);
  context.save();
  context.beginPath();
  context.arc(x, y, size, 0, 2 * Math.PI);
  const paint = context.createRadialGradient(
    x - 0.28 * size,
    y - 0.4 * size,
    0,
    x - 0.28 * size,
    y - 0.4 * size,
    1.5 * size,
  );
  paint.addColorStop(0, "#ffc07a");
  paint.addColorStop(0.45, "#ff8a1f");
  paint.addColorStop(1, "#c95c05");
  context.fillStyle = paint;
  context.fill();
  context.clip();

  // The seam, where the two halves of the ball meet: only the part on our side. y points away.
  context.beginPath();
  let drawing = false;
  for (let i = 0; i <= 48; i++) {
    const angle = (i * 2 * Math.PI) / 48;
    const p = pointOn(turn, Math.cos(angle), Math.sin(angle), 0);
    if (p.y < 0.05) {
      if (drawing) context.lineTo(x + p.x * size, y - p.z * size);
      else context.moveTo(x + p.x * size, y - p.z * size);
    }
    drawing = p.y < 0.05;
  }
  context.strokeStyle = SEAM;
  context.lineWidth = Math.max(size * 0.045, 0.8);
  context.stroke();

  context.fillStyle = MARK;
  for (const dot of DOTS) {
    const p = pointOn(turn, dot.x, dot.y, dot.z);
    if (p.y > -0.08) continue;
    // Round on the ball, so flatter towards its edge.
    const out = Math.hypot(p.x, p.z);
    context.beginPath();
    context.ellipse(
      x + p.x * size,
      y - p.z * size,
      Math.max(0.085 * size * Math.sqrt(1 - out * out), 0.2),
      0.085 * size,
      Math.atan2(-p.z, p.x),
      0,
      2 * Math.PI,
    );
    context.fill();
  }
  context.restore();
}
