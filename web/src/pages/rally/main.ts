// Entry of the "Rally" page (rally.html), an easter egg: the link preview picture
// (design/share-image.html) comes alive. A table is wheeled in, and the ball is served to you. Flick
// it back over the net, and the next serve comes, as long as you like. The button wheels the table
// away, and the page you came from is behind it.
//
// The sums are in physics.ts, shot.ts (your shot) and serve.ts, the picture in camera.ts and draw.ts,
// the ball in the hand in hand.ts, the table on its wheels in table-trip.ts, how it gets here and away
// in arrive.ts and leave.ts, the sound in sound.ts.
// This file follows the pointer and the keys, and plays the film.

import "@/styles/index.css";
import { el } from "@/lib/dom";
import { lessMotion } from "@/lib/motion";
import { changeOfPage } from "./arrive";
import { type Camera, cameraFor, raised, scaleAt, wheeled } from "./camera";
import { ballOnScreen, Stage } from "./draw";
import { Catch, heldAt, home, RollBack } from "./hand";
import { fadeOut, noteForNextPage, prepare, rollsOverNextPage, wayOut } from "./leave";
import { Lookout } from "./lookout";
import { type Flight, positionAt, STEP, type Vec } from "./physics";
import { type Serve, serve, serveSpin } from "./serve";
import { type Aim, aimOf, flightTime, landingDepth, shoot, spinOf } from "./shot";
import { Sound } from "./sound";
import { arriving, goingAway, PULL_OUT, ROLL_OVER, WHOLE_WAY } from "./table-trip";
import { rolled, STRAIGHT, type Turn, towards, turned } from "./turn";
import "./rally.css";

/** Speed of the film. 1 is real life. A little slower is easier to follow. */
const PACE = 0.85;
/** From the bounce of your shot to the next serve, in seconds. The ball has fallen behind the table. */
const NEXT = 0.75;
/** The ball appears behind the far end so long before it is hit. There is no toss. */
const APPEAR = 0.3;
/** The fade to the next page, where the table does not roll over it. */
const FADE = 0.42;
/** The ball turns 10 to 100 times a second. Drawn at that speed it would only flicker. */
const SHOWN_SPIN = 0.07;
/** The speed downwards that sounds hardest, in metres per second. */
const HARD = 3.4;

interface Hold {
  pointer: number;
  /** Taken from its place, not while it still moved. */
  fromHome: boolean;
  /** From the pointer to the lowest point of the ball, so it does not jump to the finger. */
  grip: { x: number; y: number };
  start: { x: number; y: number };
  track: { x: number; y: number; time: number }[];
}

/** A flight that is played. time is in seconds of the flight, start is on the clock of the page. */
interface Film {
  flight: Flight;
  start: number;
  time: number;
}

/** What the ball does. */
type State =
  | { is: "away" }
  | ({ is: "coming"; serve: Serve } & Film)
  | { is: "rolling"; back: RollBack | Catch; time: number }
  | { is: "resting" }
  | { is: "held"; hold: Hold }
  | ({ is: "flying" } & Film);

/**
 * What the table does, and since when. On its way in, way is how many seconds that takes, and since can
 * be still to come. On its way out, from is how many metres from its place it was then.
 */
interface Table {
  is: "arriving" | "here" | "leaving";
  since: number;
  from: number;
  way: number;
}

const app = document.getElementById("app") as HTMLElement;
const out = wayOut();
const canvas = el("canvas", { className: "rally-stage", attrs: { "aria-hidden": "true" } });
const button = el("button", { className: "rally-ball", attrs: { type: "button", "aria-label": "Play the ball" } });
const hint = el("p", { className: "rally-hint" });
const exit = el("a", { className: "rally-exit", text: out.text, attrs: { href: out.href } });
app.className = "rally";
app.append(
  el("h1", { text: "PingPongStats" }),
  el("p", { className: "rally-lead", text: "Table tennis player ratings" }),
  canvas,
  button,
  hint,
  exit,
);

const stage = new Stage(canvas);
const sound = new Sound();
const still = lessMotion();
const lookout = new Lookout();
let camera: Camera;
let state: State = { is: "away" };
let table: Table = { is: "here", since: 0, from: 0, way: 0 };
let ball: Vec = home();
/** How the ball lies in its place: you can read what is on it, at a slant and a little from above. */
const READABLE = turned(turned(STRAIGHT, { x: 0, y: 0.2, z: 0 }, 1), { x: -0.14, y: 0, z: 0 }, 1);
let turn: Turn = READABLE;
let trail: Vec[] = [];

function lookoutGoal(): number {
  if (state.is === "flying") return 1;
  // Down again with the serve, so the ball arrives where its button is.
  return state.is === "coming" && state.time < state.flight.bounces[0]!.time ? 1 : 0;
}

/** How far the table is from its place, in metres. */
function distance(now: number): number {
  const seconds = (now - table.since) / 1000;
  if (table.is === "arriving") return arriving(seconds, table.way);
  return table.is === "leaving" ? table.from + goingAway(seconds) : 0;
}

/** The camera as it is now. */
const view = (): Camera => raised(camera, lookout.height);

function draw(now = performance.now()): void {
  const position = state.is === "away" ? undefined : ball;
  const seen = state.is === "coming" ? Math.min(1 + state.time / APPEAR, 1) : 1;
  stage.draw(wheeled(view(), distance(now)), { position, seen, turn, trail });
}

function show(next: State): void {
  state = next;
  app.dataset.state = next.is;
}

function setTable(is: Table["is"], { wait = 0, way = 0 } = {}): void {
  const now = performance.now();
  table = { is, since: now + wait * 1000, from: distance(now), way };
  app.dataset.table = is;
}

/** Fit the camera to the window, and put the ball's button and the hint in their places. */
function fitWindow(): void {
  camera = cameraFor(app.clientWidth, app.clientHeight);
  document.documentElement.style.setProperty("--table-horizon", `${(100 * camera.horizon) / camera.height}%`);
  stage.resize(camera);
  const { x, y, size } = ballOnScreen(camera, home());
  app.style.setProperty("--ball-x", `${x}px`);
  app.style.setProperty("--ball-y", `${y}px`);
  app.style.setProperty("--ball-size", `${size}px`);
  draw();
}

// ---------- The table comes and goes ----------

/** From the start, also after Forward to this page. */
function begin(): void {
  app.querySelector(".rally-cover")?.remove();
  trail = [];
  ball = home();
  if (still.matches) {
    // A still picture, with the ball on the table.
    setTable("here");
    show({ is: "resting" });
    draw();
    return;
  }
  show({ is: "away" });
  // Far away, until the browser starts to change pages: it takes its picture of the table before that.
  setTable("arriving", { wait: Number.POSITIVE_INFINITY, way: PULL_OUT });
  draw();
  changeOfPage((rollsOver) => {
    if (table.is !== "arriving" || still.matches) return;
    const trip = rollsOver ? { wait: ROLL_OVER, way: PULL_OUT } : { wait: 0, way: WHOLE_WAY };
    setTable("arriving", trip);
    app.classList.toggle("from-dark", !rollsOver);
    // Most browsers allow sound here after a click on the page before. Else it starts with the first touch.
    sound.wake();
    sound.roll(trip.wait + trip.way, (part) => (1 - part) ** 1.4);
    play();
  });
}

function leave(): void {
  if (table.is === "leaving") return;
  setTable("leaving");
  sound.stop();
  dropBall();
  const seconds = still.matches ? FADE : rollsOverNextPage() ? PULL_OUT : WHOLE_WAY;
  if (!still.matches) {
    sound.roll(seconds + 0.2, (part) => part);
    play();
  }
  if (still.matches || !rollsOverNextPage()) {
    setTimeout(() => fadeOut(app, FADE * 1000), (seconds - FADE) * 1000);
  }
  // A timer, because an animation does not end in a tab that is hidden.
  setTimeout(() => {
    if (!still.matches && rollsOverNextPage()) noteForNextPage(camera.horizon / camera.height);
    out.go();
  }, seconds * 1000);
}

// ---------- The serve and the shot ----------

/** When this moment of a flight is, on the clock of the page. */
const moment = (start: number, time: number): number => start + (time / PACE) * 1000;

function soundOfBounces({ bounces }: Flight, start: number, end = Number.POSITIVE_INFINITY): void {
  for (const { time, ball: touch } of bounces) {
    if (time < end) sound.playAt(moment(start, time), -touch.velocity.z / HARD, touch.position.x);
  }
}

function comeAgain(): void {
  const next = serve(serveSpin(Math.random), Math.random);
  const start = performance.now() + (APPEAR / PACE) * 1000;
  sound.playAt(start, 0.35, next.flight.balls[0]!.position.x); // The bat.
  soundOfBounces(next.flight, start, next.end);
  trail = [];
  show({ is: "coming", serve: next, flight: next.flight, start, time: -APPEAR });
  ball = next.flight.balls[0]!.position;
  play();
}

function fire({ side, power }: Aim): void {
  const depth = landingDepth(power);
  // Where a flick from the ball's place, in this direction on the screen, meets the landing row.
  const near = scaleAt(camera, home().y);
  const far = scaleAt(camera, depth);
  const x = (ball.x * scaleAt(camera, ball.y) + side * camera.eye * (near - far)) / far;
  const flight = shoot(ball, { x, y: depth }, spinOf(power, Math.random), flightTime(power));
  const start = performance.now();
  soundOfBounces(flight, start);
  show({ is: "flying", flight, start, time: 0 });
  app.dataset.played = "";
  play();
}

/** A shot without a hand: from the keyboard, or a press that did not move the ball. */
function playShot(): void {
  if (state.is !== "resting" || table.is !== "here" || still.matches) return;
  sound.wake();
  fire({ side: (Math.random() - 0.5) * 0.9, power: 0.3 + 0.3 * Math.random() });
}

// ---------- The film ----------

let frame = 0;
let lastFrame = 0;
const play = (): void => {
  if (frame !== 0) return;
  lastFrame = performance.now();
  frame = requestAnimationFrame(tick);
};

function tick(now: number): void {
  const dt = Math.min(Math.max((now - lastFrame) / 1000, 0), 0.05);
  lastFrame = now;
  if (state.is === "rolling") rollOn(state, now);
  else if (state.is === "coming") comeOn(state, now);
  else if (state.is === "flying") flyOn(state, now);
  if (table.is === "arriving" && now - table.since >= table.way * 1000) {
    setTable("here");
    comeAgain();
  }
  const rising = lookout.step(lookoutGoal(), dt);
  const turning = showName(dt);
  draw(now);
  const moving = state.is === "rolling" || state.is === "coming" || state.is === "flying";
  frame = moving || rising || turning || table.is !== "here" ? requestAnimationFrame(tick) : 0;
}

/** On the table the ball turns until you can read it. Returns false once it is there. */
function showName(dt: number): boolean {
  if (state.is !== "rolling" && state.is !== "resting") return false;
  turn = towards(turn, READABLE, 1 - Math.exp(-7 * dt));
  return turn !== READABLE;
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
  trail = trail.slice(0, -2);
  if (!back.done) return;
  trail = [];
  ball = home();
  show({ is: "resting" });
}

/** Go on in a flight to now, but not past its end. */
function advance(film: Film, now: number, end = Number.POSITIVE_INFINITY): void {
  const { flight, start } = film;
  const before = film.time;
  let time = Math.min(Math.max(((now - start) / 1000) * PACE, before), end);
  // One frame shows the very moment of a bounce, with the ball on its shadow. It is late by less than a frame.
  const touch = flight.bounces.find((bounce) => before < bounce.time && time > bounce.time);
  if (touch) time = touch.time;
  film.time = time;
  ball = positionAt(flight, time);
  const step = Math.min(Math.max(Math.floor(time / STEP), 0), flight.balls.length - 1);
  turn = turned(turn, flight.balls[step]!.spin, Math.min(time - before, 0.05) * SHOWN_SPIN);
  trail = [];
  for (let past = 0.004; past <= 0.044 && past <= time; past += 0.004) trail.push(positionAt(flight, time - past));
}

function comeOn(coming: State & { is: "coming" }, now: number): void {
  const { flight, serve } = coming;
  if (now < coming.start) {
    coming.time = ((now - coming.start) / 1000) * PACE;
    return;
  }
  coming.time = Math.max(coming.time, 0);
  advance(coming, now, serve.end);
  if (coming.time < serve.end) return;
  const { x, y, z } = flight.balls[Math.round(serve.end / STEP)]!.velocity;
  const speed = { x: x * PACE, y: y * PACE, z: z * PACE };
  show({ is: "rolling", back: new Catch({ ...ball }, speed), time: now });
}

function flyOn(flying: State & { is: "flying" }, now: number): void {
  advance(flying, now);
  if (flying.time < flying.flight.bounces[0]!.time + NEXT * PACE) return;
  if (table.is === "here") comeAgain();
  else show({ is: "away" });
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
  if (!event.isPrimary || event.button !== 0 || table.is !== "here" || still.matches) return;
  if (state.is !== "resting" && state.is !== "rolling") return;
  sound.wake();
  const { x, y, size } = ballOnScreen(view(), ball);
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
  const { position, atEnd } = heldAt(view(), event.clientX + hold.grip.x, event.clientY + hold.grip.y);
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

function dropBall(): void {
  if (state.is !== "held") return;
  pressed = false;
  rollBack();
}
button.addEventListener("pointercancel", dropBall);
button.addEventListener("lostpointercapture", dropBall);
// Enter, Space, a tap, and the "activate" of a screen reader or voice control.
button.addEventListener("click", (event) => {
  // Without a pointer, detail is 0.
  if (event.detail === 0 || pressed) playShot();
});

// ---------- The rest ----------

exit.addEventListener("click", (event) => {
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return; // A new tab.
  event.preventDefault();
  sound.wake();
  leave();
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") leave();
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

const explain = (): void => {
  hint.textContent = still.matches ? "With less motion, the ball stays still" : "Drag the ball and let go";
  button.hidden = still.matches;
};
still.addEventListener("change", () => {
  explain();
  if (table.is !== "leaving") begin();
});
explain();
fitWindow();
begin();
// Forward to this page: the browser kept it as it was, with the table gone.
addEventListener("pageshow", ({ persisted }) => {
  if (persisted) begin();
});

// After the picture itself, so that is never slower for it.
if (document.readyState === "complete") prepare(out);
else addEventListener("load", () => prepare(out), { once: true });
