// What is printed on the ball: three stars and the name of the site, as on a real match ball, and the
// seam where its two halves meet.
//
// The ball has its own axes (turn.ts). The middle of the print is at -y, with x to its right and z up.

import { pointOn, type Turn } from "./turn";

/** The ball on the screen: its middle and its radius, in pixels. */
interface Disc {
  x: number;
  y: number;
  size: number;
}

const INK = "rgba(255, 253, 248, 0.88)";
const LINES = ["Ping Pong", "Stats"];
/** Height of the letters, and from line to line, compared with the radius of the ball. */
const LETTER = 0.2;
const LINE = 0.21;
/** Up from the middle of the print: the stars, and the first line below them. */
const STARS_UP = 0.36;
const FIRST_UP = 0.08;

/** The font is measured once at this size, and then drawn smaller. */
const FONT_SIZE = 100;
const FONT = `600 ${FONT_SIZE}px "Google Sans Flex", sans-serif`;

/**
 * Draw something flat on the ball, this far to the right of and above the middle of the print. It leans
 * and gets narrower with the ball. Inside, one is the radius of the ball, and y goes down.
 */
function stamp(context: CanvasRenderingContext2D, turn: Turn, right: number, up: number, draw: () => void): void {
  const [sinR, cosR, sinU, cosU] = [Math.sin(right), Math.cos(right), Math.sin(up), Math.cos(up)];
  const place = pointOn(turn, sinR * cosU, -cosR * cosU, sinU);
  if (place.y > -0.04) return; // On the far side, or right on the edge.
  const across = pointOn(turn, cosR, sinR, 0);
  const upwards = pointOn(turn, -sinR * sinU, cosR * sinU, cosU);
  context.save();
  context.transform(across.x, -across.z, -upwards.x, upwards.z, place.x, -place.z);
  draw();
  context.restore();
}

/** A star with five points, one high. */
const STAR = Array.from({ length: 10 }, (_, i) => {
  const angle = (i * Math.PI) / 5;
  const out = i % 2 === 0 ? 0.5 : 0.21;
  return { x: out * Math.sin(angle), y: -out * Math.cos(angle) };
});

function drawStar(context: CanvasRenderingContext2D, size: number): void {
  context.beginPath();
  for (const { x, y } of STAR) context.lineTo(x * size, y * size);
  context.closePath();
  context.fill();
}

/** One line, letter by letter, so it follows the ball. */
function drawLine(context: CanvasRenderingContext2D, turn: Turn, text: string, up: number): void {
  const scale = LETTER / FONT_SIZE;
  const width = (part: string): number => context.measureText(part).width * scale;
  const start = -width(text) / 2;
  for (const [i, letter] of [...text].entries()) {
    const right = start + width(text.slice(0, i)) + width(letter) / 2;
    stamp(context, turn, right / Math.cos(up), up, () => {
      context.scale(scale, scale);
      context.fillText(letter, 0, 0);
    });
  }
}

/** The seam runs below the print. It is a groove: a soft dark band, darker in its middle. */
const SEAM_DOWN = 1.02;
const SEAM = [
  { width: 0.13, colour: "rgba(150, 62, 0, 0.1)" },
  { width: 0.05, colour: "rgba(150, 62, 0, 0.2)" },
];

function drawSeam(context: CanvasRenderingContext2D, turn: Turn): void {
  context.beginPath();
  let drawing = false;
  for (let i = 0; i <= 64; i++) {
    const angle = (i * 2 * Math.PI) / 64;
    const out = Math.sin(angle);
    const p = pointOn(turn, Math.cos(angle), -out * Math.cos(SEAM_DOWN), -out * Math.sin(SEAM_DOWN));
    const isSeen = p.y < 0.02;
    if (isSeen && drawing) context.lineTo(p.x, -p.z);
    else if (isSeen) context.moveTo(p.x, -p.z);
    drawing = isSeen;
  }
  for (const { width, colour } of SEAM) {
    context.lineWidth = width;
    context.strokeStyle = colour;
    context.stroke();
  }
}

/** Draw all of it on a ball that is there already. */
export function drawPrint(context: CanvasRenderingContext2D, { x, y, size }: Disc, turn: Turn): void {
  context.save();
  context.translate(x, y);
  context.scale(size, size);
  drawSeam(context, turn);
  context.fillStyle = INK;
  context.font = FONT;
  context.textAlign = "center";
  context.textBaseline = "alphabetic";
  for (const side of [-1, 0, 1]) stamp(context, turn, 0.19 * side, STARS_UP, () => drawStar(context, 0.17));
  for (const [i, line] of LINES.entries()) drawLine(context, turn, line, FIRST_UP - i * LINE);
  context.restore();
}
