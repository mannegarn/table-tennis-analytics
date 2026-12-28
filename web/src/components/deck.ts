// Two pages side by side that slide: the men's and the women's list (gender-columns.ts).
//
// The page follows the finger one to one. Let go and a spring takes it the rest
// of the way, at the speed the finger had. Pulling past the end stretches the
// page and it springs back, as lists do on Android and iPhone.
//
// Both lists are part of the page itself, so scrolling down moves both, and the
// other list is at the same place when it slides in.
//
// The other page lies a little lower and in shadow, so the front one stands out.
// It is not made smaller: far down a long list its rows would no longer line up.
//
// Speed: a slide only changes transform and opacity, which the graphics card
// does without laying the page out again. The path is worked out before it
// starts, so the browser can play it without running any of this code.

import { el } from "@/lib/dom";
import { lessMotion } from "@/lib/motion";

/** 0 is the first page (men), 1 the second (women). */
export type Side = 0 | 1;

/** Finger travel before we know which way it goes. */
const DECIDE_PX = 8;
/** Let go past this part of the way, or with a quick flick, and it goes on. */
const PASS_AT = 0.3;
const FLICK_PX_PER_MS = 0.35;
const WHEEL_PX = 40;
/** A trackpad keeps sending events for a while after the fingers left it. */
const WHEEL_REST_MS = 140;
/** How much lower the page at the back lies. */
const DROP_PX = 10;

/** Past the end: the furthest it can go, as a part of the width. */
const PULL_LIMIT = 0.3;
/** How much of a pull is stretch. The rest moves the page. */
const STRETCH_PART = 0.45;
/** Starting speed of the small bump when there is nothing that way. */
const BUMP = 0.0035;

/** Spring: how fast it is (per ms), and how much it damps. 1 never overshoots. */
const SPRING_SPEED = 0.016;
const DAMP_TAP = 1;
const DAMP_SWIPE = 0.8;
const FRAME_MS = 1000 / 60;
const MAX_SPRING_MS = 700;

const clamp = (value: number, low: number, high: number): number => Math.min(high, Math.max(low, value));

/** Past the end the page follows less and less, up to a limit. */
export function pull(distance: number): number {
  const d = Math.abs(distance);
  return Math.sign(distance) * PULL_LIMIT * (1 - 1 / ((d * 0.55) / PULL_LIMIT + 1));
}

/** Where the finger puts the page: 0 to 1 as it is, and past the ends with a pull. */
export function follow(raw: number): number {
  if (raw < 0) return pull(raw);
  return raw > 1 ? 1 + pull(raw - 1) : raw;
}

/** Which page a let-go swipe ends on. speed is px per ms, left is negative. */
export function settle(from: Side, progress: number, speed: number): Side {
  if (Math.abs(speed) > FLICK_PX_PER_MS) return speed < 0 ? 1 : 0;
  const toOther = from === 0 ? progress : 1 - progress;
  return toOther > PASS_AT ? (from === 0 ? 1 : 0) : from;
}

/** The way from one place to another, one value per frame. speed: progress per ms. */
export function springPath(from: number, to: number, speed: number, damping: number): number[] {
  const path = [from];
  let x = from - to;
  let v = speed;
  const step = FRAME_MS / 8;
  for (let t = 0; t < MAX_SPRING_MS; t += FRAME_MS) {
    for (let i = 0; i < 8; i++) {
      v += (-SPRING_SPEED * SPRING_SPEED * x - 2 * damping * SPRING_SPEED * v) * step;
      x += v * step;
    }
    path.push(to + x);
    if (Math.abs(x) < 0.0008 && Math.abs(v) < 0.00002) break;
  }
  path[path.length - 1] = to;
  return path;
}

export interface Look {
  /** Where its left edge is. */
  x: number;
  /** 1 is the normal width. */
  stretch: number;
  /** How much lower it lies, in px. */
  y: number;
  /** 0 is in front, 1 is at the back in full shadow. */
  shade: number;
}

/** How a page looks when the pair is at this progress. */
export function look(index: Side, progress: number, width: number, gap: number): Look {
  const at = clamp(progress, 0, 1);
  const over = progress - at; // Past the end: below 0 pulls right, above 1 pulls left.
  const x = (index - at) * (width + gap);
  const moved = -over * width * (1 - STRETCH_PART);
  const stretched = Math.abs(over) * STRETCH_PART;
  // Only the page at that end stretches. The other one makes room for it.
  const isEnd = over !== 0 && index === (over < 0 ? 0 : 1);
  const room = over !== 0 && !isEnd ? -Math.sign(over) * stretched * width : 0;
  // It stretches from its left edge (gender-columns.css). Pulled left, the right edge
  // should hold, so the page starts further left. (Moving transform-origin
  // instead would take the animation off the graphics card.)
  const hold = isEnd && over > 0 ? -stretched * width : 0;
  const shade = Math.min(1, Math.abs(index - at));
  return {
    x: x + moved + room + hold,
    stretch: isEnd ? 1 + stretched : 1,
    y: DROP_PX * shade,
    shade,
  };
}

export interface DeckOptions {
  /** Another page is chosen. Runs as the slide starts. */
  onChange: (front: Side) => void;
  /** The finger moves the pages (0 to 1), or null once it lets go. */
  onDrag: (progress: number | null) => void;
  /** Gets every change that can make the box higher or lower, and has to run it at once. */
  resize: (change: () => void) => void;
  /**
   * Tab and screen readers skip the page at the back. For short lists: on a page with many pairs, Tab
   * would slide them all to and fro. In a list of 500 rows it takes the browser too long (85ms).
   */
  skipBack: boolean;
}

export interface Deck {
  /** On: one page at a time. Off: they are plain page parts. slide: move there. */
  setOn: (on: boolean, front: Side, slide?: boolean) => void;
  /** Slide to this page. */
  show: (side: Side) => void;
}

/** outer cuts off what sticks out; stage holds the two pages. */
export function createDeck(
  outer: HTMLElement,
  stage: HTMLElement,
  cards: readonly [HTMLElement, HTMLElement],
  { onChange, onDrag, resize, skipBack }: DeckOptions,
): Deck {
  let on = false;
  let front: Side = 0;
  /** 0 shows the first page, 1 the second. Past those it is stretched. */
  let progress = 0;
  let run: { animations: Animation[]; path: number[] } | null = null;
  let width = 0;
  let gap = 0;
  /** The pages on their way between one list and both. */
  let shift: Animation[] = [];
  /** The shadow over each page. Only its opacity changes. */
  const shades = cards.map((card) => {
    const shade = el("div", { className: "deck-shade", attrs: { "aria-hidden": "true" } });
    card.append(shade);
    return shade;
  });
  const calm = lessMotion();

  const other = (): Side => (front === 0 ? 1 : 0);

  function place(index: Side, at: number): string {
    const l = look(index, at, width, gap);
    return `translate3d(${l.x.toFixed(2)}px, ${l.y.toFixed(2)}px, 0) scaleX(${l.stretch.toFixed(4)})`;
  }

  const shadeAt = (index: Side, at: number): string => look(index, at, width, gap).shade.toFixed(3);

  function draw(at: number): void {
    progress = at;
    cards.forEach((card, i) => {
      // At rest the front page is a plain page part, so its text is sharp.
      card.style.transform = at === i ? "none" : place(i as Side, at);
    });
    shades.forEach((shade, i) => {
      shade.style.opacity = shadeAt(i as Side, at);
    });
  }

  function measure(): void {
    width = stage.offsetWidth;
    gap = Number.parseFloat(getComputedStyle(outer).getPropertyValue("--gap")) || 0;
  }

  /** The front list sets the page length. The other can be longer or shorter. */
  function rest(): void {
    resize(() => {
      cards.forEach((card, i) => {
        card.classList.toggle("is-back", i !== front);
        if (skipBack) card.inert = i !== front;
      });
      stage.style.minHeight = "";
      draw(front);
    });
  }

  /** Before a slide: room for the longer list, so nothing is cut off. */
  function prepare(): void {
    endShift();
    measure();
    resize(() => {
      stage.style.minHeight = `${Math.max(...cards.map((card) => card.offsetHeight))}px`;
    });
  }

  /** Stop a running slide where it is now. */
  function halt(): void {
    if (!run) return;
    const { animations, path } = run;
    run = null;
    const spot = (animations[0]?.effect?.getComputedTiming().progress ?? 1) * (path.length - 1);
    const before = path[Math.floor(spot)] ?? front;
    const after = path[Math.ceil(spot)] ?? before;
    draw(before + (after - before) * (spot % 1));
    for (const animation of animations) animation.cancel();
  }

  /** speed: progress per ms at the start. */
  function slideTo(to: Side, speed: number, damping: number): void {
    halt();
    if (to !== front) {
      front = to;
      if (skipBack) for (const card of cards) card.inert = false; // Until it is at rest.
      onChange(front);
    }
    if (calm.matches || (progress === to && speed === 0)) {
      rest();
      return;
    }
    const path = springPath(progress, to, speed, damping);
    // Even steps in time, and the spring is in the path itself.
    const timing: KeyframeAnimationOptions = {
      duration: (path.length - 1) * FRAME_MS,
      easing: "linear",
      fill: "forwards",
    };
    const animations = [
      ...cards.map((card, i) =>
        card.animate(
          path.map((at) => ({ transform: place(i as Side, at) })),
          timing,
        ),
      ),
      ...shades.map((shade, i) =>
        shade.animate(
          path.map((at) => ({ opacity: shadeAt(i as Side, at) })),
          timing,
        ),
      ),
    ];
    const mine = { animations, path };
    run = mine;
    void Promise.all(animations.map((a) => a.finished))
      .then(() => {
        if (run !== mine) return;
        run = null;
        rest();
        for (const animation of animations) animation.cancel();
      })
      .catch(() => {
        // Stopped by halt(): the next move carries on from there.
      });
  }

  // ---------- Between one list and both ----------

  interface Spot {
    left: number;
    y: number;
    shade: number;
  }

  /** Where the pages are on the screen now, also halfway through a move. */
  function spots(): Spot[] {
    return cards.map((card, i) => {
      const style = getComputedStyle(card);
      return {
        left: card.getBoundingClientRect().left,
        y: style.transform === "none" ? 0 : new DOMMatrixReadOnly(style.transform).m42,
        shade: on || shift.length > 0 ? Number.parseFloat(getComputedStyle(shades[i] as HTMLElement).opacity) : 0,
      };
    });
  }

  function endShift(): void {
    for (const animation of shift) animation.cancel();
    shift = [];
    outer.classList.remove("is-moving");
  }

  /**
   * The new layout is already there. Start each page where it was and let it
   * slide to its new place. The width changes at once: a changing width would
   * lay out every row again on every frame.
   */
  function shiftFrom(before: Spot[]): void {
    outer.classList.add("is-moving");
    const after = spots();
    const path = springPath(1, 0, 0, DAMP_TAP);
    const timing: KeyframeAnimationOptions = { duration: (path.length - 1) * FRAME_MS, easing: "linear" };
    const mine = cards.flatMap((card, i) => {
      const [a, b] = [before[i], after[i]];
      const shade = shades[i];
      if (!a || !b || !shade) return [];
      const x = on ? look(i as Side, front, width, gap).x : 0;
      return [
        card.animate(
          path.map((k) => ({
            transform: `translate3d(${(x + (a.left - b.left) * k).toFixed(2)}px, ${(b.y + (a.y - b.y) * k).toFixed(2)}px, 0)`,
          })),
          timing,
        ),
        shade.animate(
          path.map((k) => ({ opacity: (b.shade + (a.shade - b.shade) * k).toFixed(3) })),
          timing,
        ),
      ];
    });
    shift = mine;
    void Promise.all(mine.map((a) => a.finished))
      .then(() => {
        if (shift === mine) endShift();
      })
      .catch(() => {
        // Stopped by endShift().
      });
  }

  function show(side: Side): void {
    if (!on || (side === front && !run && progress === front)) return;
    if (!run) prepare();
    slideTo(side, 0, DAMP_TAP);
  }

  /** Nothing that way: a small stretch says so. */
  function bump(): void {
    if (run || calm.matches) return;
    prepare();
    slideTo(front, front === 0 ? -BUMP : BUMP, DAMP_TAP);
  }

  /** A light tick, on phones that can (Android). */
  function tick(): void {
    if (navigator.userActivation?.hasBeenActive) navigator.vibrate?.(8);
  }

  // ---------- Swipe ----------

  interface Drag {
    id: number;
    x: number;
    y: number;
    start: number;
    active: boolean;
    /** Letting go now would change the page. */
    passed: boolean;
    lastX: number;
    lastT: number;
    speed: number;
  }
  let drag: Drag | null = null;
  let swiped = false;

  outer.addEventListener("pointerdown", (event) => {
    swiped = false;
    // A mouse selects text and clicks. It has the buttons and the other card.
    if (!on || event.pointerType === "mouse" || !event.isPrimary) return;
    const { pointerId: id, clientX: x, clientY: y, timeStamp } = event;
    drag = { id, x, y, start: progress, active: false, passed: false, lastX: x, lastT: timeStamp, speed: 0 };
  });

  outer.addEventListener("pointermove", (event) => {
    if (!drag || event.pointerId !== drag.id) return;
    const dx = event.clientX - drag.x;
    if (!drag.active) {
      const dy = event.clientY - drag.y;
      if (Math.hypot(dx, dy) < DECIDE_PX) return;
      if (Math.abs(dx) <= Math.abs(dy)) {
        drag = null; // Scrolling the page.
        return;
      }
      if (run) halt();
      else prepare();
      drag.active = true;
      // Caught while stretched: carry on from the nearest end.
      drag.start = clamp(progress, 0, 1);
      drag.x = event.clientX; // From here, so the page does not jump.
      drag.lastX = event.clientX;
      drag.lastT = event.timeStamp;
      swiped = true;
      outer.setPointerCapture(event.pointerId);
      return;
    }
    const dt = event.timeStamp - drag.lastT;
    if (dt > 0) drag.speed = 0.6 * ((event.clientX - drag.lastX) / dt) + 0.4 * drag.speed;
    drag.lastX = event.clientX;
    drag.lastT = event.timeStamp;
    const raw = drag.start - dx / (width + gap);
    draw(calm.matches ? clamp(raw, 0, 1) : follow(raw));
    onDrag(clamp(progress, 0, 1));
    const passed = settle(front, progress, 0) !== front;
    if (passed !== drag.passed) tick();
    drag.passed = passed;
  });

  const letGo = (event: PointerEvent): void => {
    if (!drag || event.pointerId !== drag.id) return;
    const { active, speed, lastT } = drag;
    drag = null;
    if (!active) return;
    onDrag(null);
    // A finger that rested before letting go is not a flick.
    const flick = event.type === "pointerup" && event.timeStamp - lastT < 80 ? clamp(speed, -3, 3) : 0;
    const to = settle(front, progress, flick);
    // Past the end the page moves less than the finger did.
    const past = progress < 0 || progress > 1;
    slideTo(to, past ? 0 : -flick / (width + gap), DAMP_SWIPE);
  };
  outer.addEventListener("pointerup", letGo);
  outer.addEventListener("pointercancel", letGo);

  // ---------- Tap on the other card, or Tab into it ----------

  // In a long list the other card is not "inert" (skipBack): switching that made the browser
  // restyle every row, 85ms for 500 rows, right at the end of a slide.
  const onOther = (target: EventTarget | null): boolean =>
    on && target instanceof Node && cards[other()].contains(target);
  /** A tap goes through an inert card, to what is behind it. */
  const tapOnOther = ({ target, clientX: x, clientY: y }: MouseEvent): boolean => {
    if (!on || !cards[other()].inert) return onOther(target);
    const { left, right, top, bottom } = cards[other()].getBoundingClientRect();
    return x >= left && x <= right && y >= top && y <= bottom;
  };

  outer.addEventListener(
    "click",
    (event) => {
      const isOther = tapOnOther(event);
      // The end of a swipe is not a tap on the player under the finger.
      if (!swiped && !isOther) return;
      event.preventDefault();
      event.stopPropagation();
      if (!swiped) show(other());
      swiped = false;
    },
    true,
  );
  outer.addEventListener("focusin", (event) => {
    if (onOther(event.target) && !drag) show(other());
  });

  // ---------- Sideways scroll (trackpad, or Shift and the wheel) ----------

  let wheelSum = 0;
  let wheelUsed = false;
  let wheelTimer = 0;
  // Passive: the browser never has to wait for this before it scrolls.
  outer.addEventListener(
    "wheel",
    (event) => {
      if (!on || Math.abs(event.deltaX) <= Math.abs(event.deltaY)) return;
      window.clearTimeout(wheelTimer);
      wheelTimer = window.setTimeout(() => {
        wheelSum = 0;
        wheelUsed = false;
      }, WHEEL_REST_MS);
      if (wheelUsed) return;
      wheelSum += event.deltaX;
      if (Math.abs(wheelSum) < WHEEL_PX) return;
      wheelUsed = true; // One slide per push.
      const to: Side = wheelSum > 0 ? 1 : 0;
      if (to === front) bump();
      else show(to);
    },
    { passive: true },
  );

  new ResizeObserver(() => {
    if (!on || run || drag?.active || stage.offsetWidth === width) return;
    measure();
    rest();
  }).observe(stage);

  return {
    show,
    setOn(next, side, slide = false) {
      const before = slide && !calm.matches ? spots() : null;
      endShift();
      halt();
      if (drag?.active) onDrag(null);
      drag = null;
      on = next;
      front = side;
      resize(() => {
        outer.classList.toggle("is-deck", on);
        // A sideways push on a trackpad should slide the lists, not leave the page.
        document.documentElement.classList.toggle("has-deck", on);
        if (on) {
          // The lists have been here: no first-time fade when Both comes back.
          outer.classList.add("was-deck");
          measure();
          rest();
        } else {
          stage.style.minHeight = "";
          for (const card of cards) {
            card.classList.remove("is-back");
            card.inert = false;
            card.style.transform = "";
          }
          for (const shade of shades) shade.style.opacity = "";
        }
      });
      if (before) shiftFrom(before);
    },
  };
}
