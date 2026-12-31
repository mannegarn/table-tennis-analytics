// What the windows that are a sheet at the bottom of a phone have in common: the bar at the top, which
// you can swipe down to close the window, and the × beside it. Used by pop-window.ts, filter-sheet.ts
// and the month panel of Ratings. The opening and closing itself is morph.ts.

import { el } from "@/lib/dom";
import { lessMotion } from "@/lib/motion";
import type { MorphDialog } from "./morph";
import "./sheet.css";

/** Let go below this part of its height, and the sheet closes. */
const FAR = 0.25;
/** Or after a quick flick: px per ms, and at least so many px. */
const QUICK = 0.5;
const QUICK_PX = 24;
/** A finger that lay still for this long before it let go made no flick. */
const STILL_MS = 80;
/** How far from the × a finger may let go. */
const SLIP_PX = 24;
const BACK_MS = 180;

/** Whether a sheet of this height closes when it is let go. distance and speed (px per ms): downwards. */
export const fallsShut = (distance: number, speed: number, height: number): boolean =>
  distance > height * FAR || (distance > QUICK_PX && speed > QUICK);

export function closeButton(className: string, label: string): HTMLButtonElement {
  return el("button", { className, text: "×", attrs: { type: "button", "aria-label": label } });
}

/**
 * The × closes the window, also when the finger slipped a little: a browser takes that for scrolling and
 * sends no click. (sheet.css: touch-action, so that it still says where the finger let go.)
 */
function wireClose(button: HTMLElement, close: () => void): void {
  button.addEventListener("click", close);
  button.addEventListener("pointerup", ({ clientX, clientY, pointerType }) => {
    if (pointerType === "mouse") return;
    const box = button.getBoundingClientRect();
    const isNear =
      clientX > box.left - SLIP_PX &&
      clientX < box.right + SLIP_PX &&
      clientY > box.top - SLIP_PX &&
      clientY < box.bottom + SLIP_PX;
    // A moment later. If there is a click, it comes first and lands here, and not on what is behind the window.
    if (isNear) window.setTimeout(close, 60);
  });
}

/** The bar follows the finger, and the sheet with it. */
function wireSwipe(bar: HTMLElement, dialog: HTMLDialogElement, close: MorphDialog["close"]): void {
  let finger: { id: number; from: number; y: number; at: number; speed: number } | null = null;
  const distance = (): number => (finger ? Math.max(0, finger.y - finger.from) : 0);

  bar.addEventListener("pointerdown", (event) => {
    // While it grows or shrinks, morph.ts moves it.
    if (!event.isPrimary || event.button !== 0 || dialog.classList.contains("is-moving")) return;
    finger = { id: event.pointerId, from: event.clientY, y: event.clientY, at: event.timeStamp, speed: 0 };
    bar.setPointerCapture(event.pointerId);
  });
  bar.addEventListener("pointermove", (event) => {
    if (finger?.id !== event.pointerId) return;
    const time = event.timeStamp - finger.at;
    if (time > 0) finger.speed = (event.clientY - finger.y) / time;
    finger.y = event.clientY;
    finger.at = event.timeStamp;
    dialog.style.transform = `translateY(${distance()}px)`;
  });
  const letGo = (event: PointerEvent): void => {
    if (finger?.id !== event.pointerId) return;
    const down = distance();
    const speed = event.timeStamp - finger.at > STILL_MS ? 0 : finger.speed;
    finger = null;
    if (event.type === "pointerup" && fallsShut(down, speed, dialog.offsetHeight)) {
      close(down);
      return;
    }
    dialog.style.transform = "";
    if (down === 0 || lessMotion().matches) return;
    dialog.animate([{ transform: `translateY(${down}px)` }, { transform: "none" }], {
      duration: BACK_MS,
      easing: "ease-out",
    });
  };
  bar.addEventListener("pointerup", letGo);
  bar.addEventListener("pointercancel", letGo);
  dialog.addEventListener("close", () => {
    finger = null;
    dialog.style.transform = "";
  });
}

/**
 * Give a window the bar and a working ×. On a computer the bar is not there. content: the box in the window
 * that has the ×. The bar goes in there too: that box is a layer of its own (morph.css), and from outside it
 * the bar would lie over the ×.
 */
export function asSheet(
  dialog: HTMLDialogElement,
  content: HTMLElement,
  button: HTMLElement,
  morph: MorphDialog,
): void {
  const bar = el("div", { className: "sheet-bar", attrs: { "aria-hidden": "true" } });
  content.prepend(bar);
  wireClose(button, () => morph.close());
  wireSwipe(bar, dialog, morph.close);
}
