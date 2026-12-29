// A window over the page that you can come back to. It has the look and the motion of the player
// pop-up: it grows out of the tapped button (morph.ts), and on a phone it is a sheet at the bottom.
//
// Opening adds a history entry with what the window shows. So Back closes it, and Back from a
// page you opened out of it, a reload and Forward show it again as it was.

import { el } from "@/lib/dom";
import { type MorphDialog, morphDialog } from "./morph";
import "./pop-window.css";

export interface PopWindow<View> {
  /** Grows out of button, which has the focus again after closing. */
  open: (view: View, button: HTMLElement) => void;
  /** Remember a change of what the window shows. */
  keep: (view: View) => void;
  /** After a return to the page: open the window again if it was open. Call once the page is there. */
  restore: () => void;
  /** See morph.ts. */
  settled: MorphDialog["settled"];
}

interface PopWindowOptions<View> {
  /** Its name in the history. Another one for each window. */
  name: string;
  /** ID of the heading in content. */
  labelledBy: string;
  content: HTMLElement;
  /** Fill the content, before the window opens. */
  fill: (view: View) => void;
  /** Runs when the content is on the screen, so it can be scrolled. */
  shown?: (view: View) => void;
  /**
   * The button that opens this view, for the focus after a return. Without this the window does not
   * open again: Back, Forward and a reload skip its history entry.
   */
  buttonFor?: (view: View) => HTMLElement | null;
}

export function popWindow<View>(options: PopWindowOptions<View>): PopWindow<View> {
  const { name, labelledBy, content, fill, shown, buttonFor } = options;
  const closeButton = el("button", {
    className: "pop-window-close",
    text: "×",
    attrs: { type: "button", "aria-label": "Close" },
  });
  const inner = el("div", { className: "pop-window-inner" }, [closeButton, content]);
  const dialog = el("dialog", { className: "pop-window", attrs: { "aria-labelledby": labelledBy } }, [inner]);
  document.body.append(dialog);
  const morph = morphDialog(dialog, inner);

  /** What the history entry of now says the window shows. Null on an entry without the window. */
  const entry = (): { view: View } | null => {
    const state = history.state as { popup?: string; view?: View } | null;
    return state?.popup === name && state.view !== undefined ? { view: state.view } : null;
  };
  let current: View | null = null;
  let button: HTMLElement | null = null;
  // Set while our own history.back() is on its way. A new opening waits for it.
  let goingBack: Promise<void> | null = null;

  function show(view: View, from: HTMLElement | null): void {
    current = view;
    button = from;
    fill(view);
    morph.open(from);
    shown?.(view);
  }
  const restore = (): void => {
    const saved = entry();
    if (!saved || dialog.open) return;
    if (buttonFor) show(saved.view, buttonFor(saved.view));
    else history.back();
  };

  closeButton.addEventListener("click", () => morph.close());
  // Chrome only empties a search box on the first Esc.
  dialog.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.isComposing) return;
    event.preventDefault();
    morph.close();
  });
  // Pressed and let go outside. Not when text in a box was selected with the mouse and let go there,
  // and not the second click of a double click on the button.
  let pressedOutside = false;
  dialog.addEventListener("pointerdown", (event) => {
    pressedOutside = event.target === dialog;
  });
  dialog.addEventListener("click", (event) => {
    if (pressedOutside && event.target === dialog && event.detail < 2) morph.close();
  });
  dialog.addEventListener("close", () => {
    button?.focus({ preventScroll: true });
    if (!entry()) return; // Closed by Back: nothing to undo.
    goingBack = new Promise((resolve) => {
      window.addEventListener("popstate", () => resolve(), { once: true });
    });
    history.back();
  });
  window.addEventListener("popstate", () => {
    if (goingBack) {
      goingBack = null; // Our own step back after closing.
      return;
    }
    if (entry()) restore();
    else if (dialog.open) morph.close();
  });

  return {
    open: (view, from) => {
      if (dialog.open) return;
      show(view, from);
      void (goingBack ?? Promise.resolve()).then(() => {
        if (dialog.open) history.pushState({ popup: name, view: current }, "", location.href);
      });
    },
    keep: (view) => {
      current = view;
      if (entry()) history.replaceState({ popup: name, view }, "", location.href);
    },
    restore,
    settled: morph.settled,
  };
}
