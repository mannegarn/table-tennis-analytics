// Phone-style "pop out" for dialogs: the window grows out of the thing you
// tapped (a button, a player photo) and shrinks back into it when closed,
// like apps opening from their icon on Android.
//
// How: the dialog is drawn at its final place, then scaled and moved so it
// starts exactly over the tapped element, and animated to its real size.
// Its content fades in once it has some size, so the squashed start is
// never seen. Closing runs the same steps backwards, then closes.
//
// Speed: while the dialog moves it has the class "is-moving", which turns
// off the dialog's own blur (morph.css). Redrawing a blur on every frame is
// what made the old pop-out stutter on phones. It fades in once it lands.
// The dimmed page behind fades in together with the window, blur and all.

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

export interface MorphDialog {
  /** Show the dialog, growing out of origin (or a plain fade-in without one). */
  open: (origin: Element | null) => void;
  /** Shrink back into the origin, then close. Safe to call twice. */
  close: () => void;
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
function overOrigin(from: DOMRect, to: DOMRect, fromRadius: number): Keyframe {
  const sx = from.width / to.width;
  const sy = from.height / to.height;
  return {
    transform: `translate(${from.left - to.left}px, ${from.top - to.top}px) scale(${sx}, ${sy})`,
    // Undo the scale on the corners, so a round photo stays round.
    borderRadius: `${fromRadius / sx}px / ${fromRadius / sy}px`,
  };
}

/** The corner radius of the origin, e.g. half its width for a round photo. */
function radiusOf(origin: Element, rect: DOMRect): number {
  const value = Number.parseFloat(getComputedStyle(origin).borderTopLeftRadius);
  return Number.isFinite(value) ? Math.min(value, rect.width / 2, rect.height / 2) : 12;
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
  // Only the animations made here, so CSS animations inside are left alone.
  let running: Animation[] = [];
  let opened: Promise<boolean> = Promise.resolve(true);

  const stopAll = (): void => {
    for (const a of running) a.cancel();
    running = [];
  };
  const show = (): void => {
    if (modal()) dialog.showModal();
    else dialog.show();
  };
  /** Fade the dimming behind the dialog. Only modal dialogs have it. */
  const fadeBackdrop = (frames: Keyframe[], timing: KeyframeAnimationOptions): Animation[] =>
    dialog.matches(":modal") ? [dialog.animate(frames, { ...timing, pseudoElement: "::backdrop" })] : [];
  const finalRadius = (): string => getComputedStyle(dialog).borderRadius;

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
    const grow =
      from && start && onScreen(start)
        ? dialog.animate(
            [
              { ...overOrigin(start, to, radiusOf(from, start)), transformOrigin: "top left" },
              { transform: "none", borderRadius: finalRadius(), transformOrigin: "top left" },
            ],
            timing,
          )
        : dialog.animate(
            [
              { transform: "scale(0.92)", opacity: 0 },
              { transform: "none", opacity: 1 },
            ],
            timing,
          );
    running = [
      grow,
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

  function close(): void {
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
    const shrink =
      origin && end && onScreen(end)
        ? dialog.animate(
            [
              { transform: "none", borderRadius: finalRadius(), transformOrigin: "top left" },
              { ...overOrigin(end, to, radiusOf(origin, end)), transformOrigin: "top left" },
            ],
            timing,
          )
        : dialog.animate(
            [
              { transform: "none", opacity: 1 },
              { transform: "scale(0.92)", opacity: 0 },
            ],
            timing,
          );
    running = [
      shrink,
      content.animate([{ opacity: 1 }, { opacity: 0, offset: 0.5 }, { opacity: 0 }], timing),
      ...fadeBackdrop([{ opacity: 1 }, { opacity: 0 }], timing),
    ];
    shrink.finished
      .catch(() => undefined) // Cancelled by a new open(): nothing to do.
      .then(() => {
        if (!closing) return;
        closing = false;
        dialog.close();
        stopAll(); // Drop the "forwards" end state, ready for the next open.
      });
  }

  // Esc: run the closing animation instead of closing at once.
  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    close();
  });

  // Browsers send "cancel" only to modal dialogs, so a non-modal one listens
  // for Esc itself, while the focus is inside it.
  dialog.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !dialog.matches(":modal")) close();
  });

  return { open, close, settled: () => opened };
}
