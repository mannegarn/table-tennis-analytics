// Entry of the "Rally" page (rally.html), an easter egg: the link preview picture
// (design/share-image.html) comes alive. Flick the ball, it flies over the net, bounces on the
// far half, and the About page opens.
//
// The sums are in physics.ts and shot.ts, the picture in camera.ts and draw.ts, the sound in
// sound.ts. This file follows the pointer and the keys, and plays the shot.

import "@/styles/index.css";
import { el } from "@/lib/dom";
import { lessMotion } from "@/lib/motion";
import { type Camera, cameraFor, raised, scaleAt } from "./camera";
import { ballOnScreen, Stage } from "./draw";
import { heldAt, home, RollBack } from "./hand";
import { ABOUT, fadeToAbout, openAbout, prepareAbout } from "./leave";
import { type Flight, positionAt, STEP, type Vec } from "./physics";
import { type Aim, aimOf, flightTime, landingDepth, shoot, spinOf } from "./shot";
import { Sound } from "./sound";
import { rolled, type Turn, turned } from "./turn";
import "./rally.css";

/** Speed of the film. 1 is real life. A little slower is easier to follow. */
const PACE = 0.85;
/** After the bounce, in seconds: when the fade starts, and how long it takes. */
const WATCH = 0.36;
const FADE = 0.42;
/** The ball turns 50 to 100 times a second. Drawn at that speed it would only flicker. */
const SHOWN_SPIN = 0.07;
/** The speed downwards that sounds hardest, in metres per second. */
const HARD = 3.4;

interface Hold {
  pointer: number;
  /** Taken from its place, not while it rolled back. */
  fromHome: boolean;
  /** From the pointer to the lowest point of the ball, so it does not jump to the finger. */
  grip: { x: number; y: number };
  start: { x: number; y: number };
  track: { x: number; y: number; time: number }[];
}

type State =
  | { is: "resting" }
  | { is: "held"; hold: Hold }
  | { is: "rolling"; back: RollBack; time: number }
  | { is: "flying"; flight: Flight; start: number; time: number; bounce: number; fading: boolean }
  | { is: "leaving" };

const app = document.getElementById("app") as HTMLElement;
const canvas = el("canvas", { className: "rally-stage", attrs: { "aria-hidden": "true" } });
const button = el("button", { className: "rally-ball", attrs: { type: "button" } });
const hint = el("p", { className: "rally-hint" });
const skip = el("a", { className: "rally-skip", text: "Skip", attrs: { href: ABOUT, "aria-label": "Skip to About" } });
app.className = "rally";
app.append(
  el("h1", { text: "PingPongStats" }),
  el("p", { className: "rally-lead", text: "Table tennis player ratings" }),
  canvas,
  button,
  hint,
  skip,
);

const stage = new Stage(canvas);
const sound = new Sound();
let camera: Camera;
let state: State = { is: "resting" };
let ball: Vec = home();
/** How the ball lies at the start: the seam runs over it at a slant, and the dots are on the other side. */
let turn: Turn = turned(
  turned(
    [
      { x: 1, y: 0, z: 0 },
      { x: 0, y: 1, z: 0 },
      { x: 0, y: 0, z: 1 },
    ],
    { x: 0.5, y: 0, z: 2.6 },
    1,
  ),
  { x: 0, y: 0.45, z: 0 },
  1,
);
let trail: Vec[] = [];

function draw(): void {
  const part = state.is === "flying" ? Math.min(state.time / state.bounce, 1) : 0;
  // Starts and stops softly.
  stage.draw(raised(camera, part * part * (3 - 2 * part)), { position: ball, turn, trail });
}

function show(next: State): void {
  state = next;
  app.dataset.state = next.is;
}

/** Fit the camera to the window, and put the ball's button and the hint in their places. */
function fitWindow(): void {
  camera = cameraFor(app.clientWidth, app.clientHeight);
  stage.resize(camera);
  const { x, y, size } = ballOnScreen(camera, home());
  app.style.setProperty("--ball-x", `${x}px`);
  app.style.setProperty("--ball-y", `${y}px`);
  app.style.setProperty("--ball-size", `${size}px`);
  draw();
}

// ---------- The shot ----------

function fire({ side, power }: Aim): void {
  const depth = landingDepth(power);
  // Where a flick from the ball's place, in this direction on the screen, meets the landing row.
  const near = scaleAt(camera, home().y);
  const far = scaleAt(camera, depth);
  const x = (ball.x * scaleAt(camera, ball.y) + side * camera.eye * (near - far)) / far;
  const flight = shoot(ball, { x, y: depth }, spinOf(power, Math.random), flightTime(power));
  const bounce = flight.bounces[0]!;
  const start = performance.now();
  const hardness = -bounce.ball.velocity.z / HARD;
  sound.playAt(start + (bounce.time / PACE) * 1000, hardness, bounce.ball.position.x);
  show({ is: "flying", flight, start, time: 0, bounce: bounce.time, fading: false });
  play();
}

/** A shot without a hand: from the keyboard, or a press that did not move the ball. */
function playShot(): void {
  if (state.is !== "resting") return;
  if (lessMotion().matches) {
    leave(FADE);
    return;
  }
  sound.wake();
  fire({ side: (Math.random() - 0.5) * 0.9, power: 0.3 + 0.3 * Math.random() });
}

function leave(seconds: number): void {
  if (state.is === "leaving") return;
  show({ is: "leaving" });
  fadeToAbout(app, seconds * 1000);
}

// ---------- The film ----------

let frame = 0;
const play = (): void => {
  if (frame === 0) frame = requestAnimationFrame(tick);
};

function tick(now: number): void {
  frame = 0;
  if (state.is === "rolling") rollOn(state, now);
  else if (state.is === "flying") flyOn(state, now);
  draw();
  if (state.is === "rolling" || state.is === "flying") play();
}

function rollOn(rolling: State & { is: "rolling" }, now: number): void {
  const { back } = rolling;
  // In fixed steps, so it is the same on every screen. After a pause it does not catch up.
  let steps = Math.min(Math.floor((now - rolling.time) / 1000 / STEP), 60);
  rolling.time = steps === 60 ? now : rolling.time + Math.max(steps, 0) * STEP * 1000;
  const from = { ...back.position };
  for (; steps > 0; steps--) {
    const hit = back.step(STEP);
    if (hit > 0) sound.playAt(performance.now(), (0.3 * hit) / HARD, back.position.x);
  }
  moveTo({ ...back.position }, from);
  if (!back.done) return;
  ball = home();
  show({ is: "resting" });
}

function flyOn(flying: State & { is: "flying" }, now: number): void {
  const { flight, start, bounce } = flying;
  const before = flying.time;
  let time = Math.max(((now - start) / 1000) * PACE, before);
  // One frame shows the very moment of the bounce, with the ball on its shadow. It is late by less than a frame.
  if (before < bounce && time > bounce) time = bounce;
  flying.time = time;
  ball = positionAt(flight, time);
  const step = Math.min(Math.floor(time / STEP), flight.balls.length - 1);
  turn = turned(turn, flight.balls[step]!.spin, Math.min(time - before, 0.05) * SHOWN_SPIN);
  trail = [];
  for (let past = 0.004; past <= 0.044 && past <= time; past += 0.004) trail.push(positionAt(flight, time - past));
  if (!flying.fading && time > bounce + WATCH * PACE) {
    flying.fading = true;
    fadeToAbout(app, FADE * 1000);
  }
}

/** Move the ball in the hand or over the table. It rolls along. */
function moveTo(to: Vec, from: Vec): void {
  // As big as it is drawn, else it would seem to slide.
  turn = rolled(turn, to.x - from.x, to.y - from.y, camera.ball);
  ball = to;
}

// ---------- The pointer ----------

function rollBack(): void {
  show({ is: "rolling", back: new RollBack({ ...ball }), time: performance.now() });
  play();
}

function letGo(hold: Hold): void {
  const last = hold.track.at(-1)!;
  // The speed of the last moments. A hand that stopped before letting go has none.
  const now = performance.now();
  const recent = hold.track.filter(({ time }) => now - time < 90);
  const first = recent[0] ?? last;
  const seconds = Math.max((now - first.time) / 1000, 0.016);
  const aim = aimOf({
    speed: { x: (last.x - first.x) / seconds, y: (last.y - first.y) / seconds },
    moved: { x: last.x - hold.start.x, y: last.y - hold.start.y },
  });
  if (aim) fire(aim);
  else rollBack();
}

/** The ball was pressed and has not moved since. Letting go is then a click, and not the end of a drag. */
let pressed = false;

button.addEventListener("pointerdown", (event) => {
  pressed = event.isPrimary && event.button === 0;
  if (!event.isPrimary || event.button !== 0 || lessMotion().matches) return;
  if (state.is !== "resting" && state.is !== "rolling") return;
  sound.wake();
  const { x, y, size } = ballOnScreen(camera, ball);
  const at = { x: event.clientX, y: event.clientY };
  const low = y + size * 0.98;
  show({
    is: "held",
    hold: {
      pointer: event.pointerId,
      fromHome: state.is === "resting",
      grip: { x: x - at.x, y: low - at.y },
      start: at,
      track: [{ ...at, time: performance.now() }],
    },
  });
  button.setPointerCapture(event.pointerId);
});

button.addEventListener("pointermove", (event) => {
  if (state.is !== "held" || event.pointerId !== state.hold.pointer) return;
  const { hold } = state;
  hold.track.push({ x: event.clientX, y: event.clientY, time: performance.now() });
  if (hold.track.length > 40) hold.track.shift();
  const { position, atEnd } = heldAt(camera, event.clientX + hold.grip.x, event.clientY + hold.grip.y);
  moveTo(position, ball);
  play();
  // The arm is stretched: a hand that is still moving fast lets the ball go here.
  const past = hold.track.at(-4) ?? hold.track[0]!;
  const speed = (past.y - event.clientY) / Math.max(performance.now() - past.time, 8);
  if (atEnd && speed > 0.5) letGo(hold);
});

button.addEventListener("pointerup", (event) => {
  if (state.is !== "held" || event.pointerId !== state.hold.pointer) return;
  sound.wake(); // On a phone, only the end of a touch may start sound.
  const { hold } = state;
  const moved = hold.track.some(({ x, y }) => Math.hypot(x - hold.start.x, y - hold.start.y) > 4);
  // A press that did not move the ball is a click, and that one plays the shot.
  pressed = !moved;
  if (moved) letGo(hold);
  else if (hold.fromHome) show({ is: "resting" });
  else rollBack();
});

const dropBall = (): void => {
  if (state.is !== "held") return;
  pressed = false;
  rollBack();
};
button.addEventListener("pointercancel", dropBall);
button.addEventListener("lostpointercapture", dropBall);
// Enter, Space, a tap, and the "activate" of a screen reader or voice control.
button.addEventListener("click", (event) => {
  // Without a pointer, detail is 0.
  if (event.detail === 0 || pressed) playShot();
});

// ---------- The rest ----------

function skipNow(): void {
  sound.stop();
  openAbout();
}

skip.addEventListener("click", (event) => {
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return; // A new tab.
  event.preventDefault();
  skipNow();
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") skipNow();
});

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) return;
  // Nothing sounds or waits in a hidden tab. A ball in the air has landed when the visitor is back.
  sound.stop();
  dropBall();
});

new ResizeObserver(() => {
  dropBall();
  fitWindow();
}).observe(app);

const still = lessMotion();
const explain = (): void => {
  hint.textContent = still.matches ? "Press the ball" : "Drag the ball and let go";
};
still.addEventListener("change", explain);
explain();
button.setAttribute("aria-label", "Play the ball, then open About");
show({ is: "resting" });
fitWindow();

// After the picture itself, so that is never slower for it.
if (document.readyState === "complete") prepareAbout();
else addEventListener("load", prepareAbout, { once: true });
