// Phone-style "pop out" for dialogs: the window grows out of the thing you
// tapped (a button, a player photo) and shrinks back into it when closed,
// like apps opening from their icon on Android.
//
// How: the dialog is drawn at its final place, then scaled and moved so it
// starts exactly over the tapped element, and animated to its real size.
// It fades in over the first frames and its content a little later, so the
// squashed start is never seen. Closing runs the same steps backwards, then closes.
//
// Speed: only transform and opacity may change here. The graphics card moves
// those by itself. One other property (border-radius was one) takes the whole
// animation off it: the window was then drawn again on every frame, and on a
// phone parts of it were missing for a moment.
// While the dialog moves it has the class "is-moving", which turns off the
// dialog's own blur (morph.css). It fades in once it lands.
// The dimmed page behind fades in together with the window, blur and all.
//
// Escape and a click on the dimmed page close every such window. That is here, and not in each window,
// because each of the exceptions below was once a bug in one of them.

import { lessMotion } from "@/lib/motion";
import "./morph.css";

const OPEN_MS = 320;
// Closing is about 60% of opening: leaving should feel quicker than arriving.
const CLOSE_MS = 200;
// Opening: Android's "emphasized decelerate", a quick start that settles.
// Closing: a plain accelerate that starts moving at once, so a tap on the
// close button never feels ignored.
const OPEN_EASE = "cubic-bezier(0.05, 0.7, 0.1, 1)";
const CLOSE_EASE = "cubic-bezier(0.3, 0, 1, 1)";
const MOVING = "is-moving";
/** The part of the way in which the small window fades in (or out, when closing). */
const FADE_PART = 0.15;

export interface MorphDialog {
  /** Show the dialog, growing out of origin (or a plain fade-in without one). */
  open: (origin: Element | null) => void;
  /**
   * Shrink back into the origin, then close. Safe to call twice. from: it was swiped down by so many
   * px (sheet.ts), so it goes on from there and out at the bottom.
   */
  close: (from?: number) => void;
  /**
   * Resolves once the opening animation has ended: true if the window
   * landed open, false if it was cut short by a close. Wait for it before
   * heavy work such as drawing a chart, so that work does not make the
   * animation stutter, and skip the work on false.
   */
  settled: () => Promise<boolean>;
}

/** True when at least part of the rect is on screen. */
function onScreen(r: DOMRect): boolean {
  return r.width > 0 && r.bottom > 0 && r.top < window.innerHeight && r.right > 0 && r.left < window.innerWidth;
}

/** Keyframe for the dialog sitting over rect `from`, when its real box is `to`. */
function overOrigin(from: DOMRect, to: DOMRect): Keyframe {
  const x = from.left - to.left;
  const y = from.top - to.top;
  return { transform: `translate(${x}px, ${y}px) scale(${from.width / to.width}, ${from.height / to.height})` };
}

/**
 * Wrap a dialog so it opens and closes with the pop-out. content is the
 * dialog's inner box, which fades while the window grows. modal says, at
 * each opening, whether the dialog blocks the page behind it.
 */
export function morphDialog(
  dialog: HTMLDialogElement,
  content: HTMLElement,
  modal: () => boolean = () => true,
): MorphDialog {
  let origin: Element | null = null;
  let closing = false;
  let closings = 0;
  // Only the animations made here, so CSS animations inside are left alone.
  let running: Animation[] = [];
  let opened: Promise<boolean> = Promise.resolve(true);

  const stopAll = (): void => {
    for (const a of running) a.cancel();
    running = [];
  };
  dialog.classList.add("morph");
  content.classList.add("morph-content");
  const show = (): void => {
    if (modal()) dialog.showModal();
    else dialog.show();
  };
  /** Fade the dimming behind the dialog. Only modal dialogs have it. */
  const fadeBackdrop = (frames: Keyframe[], timing: KeyframeAnimationOptions): Animation[] =>
    dialog.matches(":modal") ? [dialog.animate(frames, { ...timing, pseudoElement: "::backdrop" })] : [];

  function open(from: Element | null): void {
    origin = from;
    closing = false;
    stopAll();
    if (lessMotion().matches) {
      dialog.classList.remove(MOVING);
      show();
      opened = Promise.resolve(true);
      return;
    }
    // Before show(), so the blur is never drawn at the small start size.
    dialog.classList.add(MOVING);
    show();

    const to = dialog.getBoundingClientRect();
    const start = from?.getBoundingClientRect();
    const timing = { duration: OPEN_MS, easing: OPEN_EASE };
    const fromOrigin = start !== undefined && onScreen(start);
    dialog.classList.toggle("from-origin", fromOrigin);
    const grow = dialog.animate(
      [fromOrigin ? overOrigin(start, to) : { transform: "scale(0.92)" }, { transform: "none" }],
      timing,
    );
    running = [
      grow,
      dialog.animate([{ opacity: 0 }, { opacity: 1 }], {
        duration: fromOrigin ? OPEN_MS * FADE_PART : OPEN_MS,
        easing: fromOrigin ? "linear" : OPEN_EASE,
      }),
      content.animate([{ opacity: 0 }, { opacity: 0, offset: 0.3 }, { opacity: 1 }], timing),
      ...fadeBackdrop([{ opacity: 0 }, { opacity: 1 }], { duration: OPEN_MS, easing: "ease-out" }),
    ];
    opened = grow.finished.then(
      () => {
        // Landed: let the blur fade in, unless a close() has already begun.
        if (closing) return false;
        dialog.classList.remove(MOVING);
        return true;
      },
      () => false, // Cancelled by close() or a new open(): that one decides.
    );
  }

  function close(from?: number): void {
    if (!dialog.open || closing) return;
    if (lessMotion().matches) {
      dialog.close();
      return;
    }
    closing = true;
    stopAll();
    dialog.classList.add(MOVING);
    const to = dialog.getBoundingClientRect();
    const end = origin?.isConnected ? origin.getBoundingClientRect() : null;
    const timing: KeyframeAnimationOptions = { duration: CLOSE_MS, easing: CLOSE_EASE, fill: "forwards" };
    const toOrigin = from === undefined && end !== null && onScreen(end);
    dialog.classList.toggle("from-origin", toOrigin);
    const way: Keyframe[] =
      from === undefined
        ? [{ transform: "none" }, toOrigin ? overOrigin(end, to) : { transform: "scale(0.92)" }]
        : [{ transform: `translateY(${from}px)` }, { transform: "translateY(100%)" }];
    const shrink = dialog.animate(way, timing);
    running = [
      shrink,
      dialog.animate(
        [{ opacity: 1 }, { opacity: 1, offset: toOrigin || from !== undefined ? 1 - FADE_PART : 0 }, { opacity: 0 }],
        timing,
      ),
      content.animate([{ opacity: 1 }, { opacity: 0, offset: 0.5 }, { opacity: 0 }], timing),
      ...fadeBackdrop([{ opacity: 1 }, { opacity: 0 }], timing),
    ];
    const own = ++closings;
    const finish = (): void => {
      if (!closing || own !== closings) return;
      closing = false;
      dialog.close();
      stopAll(); // Drop the "forwards" end state, ready for the next open.
    };
    shrink.finished.then(finish, () => undefined); // Cancelled by a new open(): nothing to do.
    // If the animation never gets to its end, the window would stay, and ignore every next tap on its ×.
    window.setTimeout(finish, 2 * CLOSE_MS);
  }

  // Esc: run the closing animation instead of closing at once.
  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    close();
  });

  // Browsers send "cancel" only to modal dialogs, so a non-modal one listens for Esc itself, while the
  // focus is inside it. A modal one does too: with text in a search box, the first Esc in Chrome only
  // empties the box, and the window stayed open. isComposing: that Esc ends the input of a Japanese word.
  dialog.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.isComposing) return;
    if (dialog.matches(":modal")) event.preventDefault();
    close();
  });

  // The dimmed page around the content is the dialog itself. Pressed and let go there, so not when the mouse
  // selected text or moved a slider and was let go outside. And not the second click of a double click on
  // the button that opened it.
  let pressedOutside = false;
  dialog.addEventListener("pointerdown", (event) => {
    pressedOutside = event.target === dialog;
  });
  dialog.addEventListener("click", (event) => {
    if (pressedOutside && event.target === dialog && event.detail < 2) close();
  });

  return { open, close, settled: () => opened };
}
