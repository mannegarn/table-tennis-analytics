// Phone-style "pop out" for dialogs: the window grows out of the thing you
// tapped (a button, a player photo) and shrinks back into it when closed,
// like apps opening from their icon on Android.
//
// How: the dialog is drawn at its final place, then scaled and moved so it
// starts exactly over the tapped element, and animated to its real size.
// Its content fades in once it has some size, so the squashed start is
// never seen. Closing runs the same steps backwards, then closes.

const OPEN_MS = 460;
const CLOSE_MS = 300;
// Android's "emphasized" curves: a quick start that settles slowly when
// opening, a gentle start that speeds up into the icon when closing.
const OPEN_EASE = "cubic-bezier(0.05, 0.7, 0.1, 1)";
const CLOSE_EASE = "cubic-bezier(0.3, 0, 0.8, 0.15)";

export interface MorphDialog {
  /** Show the dialog, growing out of origin (or a plain fade-in without one). */
  open: (origin: Element | null) => void;
  /** Shrink back into the origin, then close. Safe to call twice. */
  close: () => void;
}

function calm(): boolean {
  return matchMedia("(prefers-reduced-motion: reduce)").matches;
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
 * dialog's inner box, which fades while the window grows.
 */
export function morphDialog(dialog: HTMLDialogElement, content: HTMLElement): MorphDialog {
  let origin: Element | null = null;
  let closing = false;
  // Only the animations made here, so CSS animations inside are left alone.
  let running: Animation[] = [];

  const stopAll = (): void => {
    for (const a of running) a.cancel();
    running = [];
  };
  const finalRadius = (): string => getComputedStyle(dialog).borderRadius;

  function open(from: Element | null): void {
    origin = from;
    closing = false;
    stopAll();
    dialog.showModal();
    if (calm()) return;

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
        : dialog.animate([{ transform: "scale(0.92)", opacity: 0 }, { transform: "none", opacity: 1 }], timing);
    running = [
      grow,
      content.animate([{ opacity: 0 }, { opacity: 0, offset: 0.3 }, { opacity: 1 }], timing),
      dialog.animate([{ opacity: 0 }, { opacity: 1 }], { duration: OPEN_MS * 0.7, pseudoElement: "::backdrop" }),
    ];
  }

  function close(): void {
    if (!dialog.open || closing) return;
    if (calm()) {
      dialog.close();
      return;
    }
    closing = true;
    stopAll();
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
        : dialog.animate([{ transform: "none", opacity: 1 }, { transform: "scale(0.92)", opacity: 0 }], timing);
    running = [
      shrink,
      content.animate([{ opacity: 1 }, { opacity: 0, offset: 0.5 }, { opacity: 0 }], timing),
      dialog.animate([{ opacity: 1 }, { opacity: 0 }], { ...timing, pseudoElement: "::backdrop" }),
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

  return { open, close };
}
