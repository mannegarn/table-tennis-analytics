// Tabs inside a page: a row of buttons, and under it the panels of the chosen tab. The row stays
// under the top bar while you scroll. A tab is drawn when it is first opened. Changing never makes
// the page jump: only from further down does the new tab start at its top. Used by the player page.

import { el } from "@/lib/dom";
import { slidingPill } from "./sliding-pill";
import "./page-tabs.css";

/** Draws one panel. Null when there is nothing to show in it. */
export type Panel = (() => HTMLElement) | null;

export interface PageTabs<T extends string> {
  element: HTMLElement;
  /** Under the row. A message can stand here until the panels come. */
  body: HTMLElement;
  /** The panels of each tab, once the data is here. A tab without any goes away. */
  fill: (panels: Record<T, Panel[]>) => void;
  open: (id: T) => void;
  shown: () => T;
}

/** label is what a screen reader says the tabs are for. onPick runs only after a choice of the visitor. */
export function pageTabs<T extends string>(
  label: string,
  names: Record<T, string>,
  start: T,
  onPick: (id: T) => void,
): PageTabs<T> {
  let shown = start;
  let panels: Record<T, Panel[]> | null = null;
  let tabs = (Object.keys(names) as T[]).map((id) => {
    const button = el("button", {
      text: names[id],
      attrs: { type: "button", role: "tab", id: `tab-${id}`, "aria-controls": `tab-panel-${id}` },
    });
    button.addEventListener("click", () => pick(id));
    const box = el("div", { attrs: { role: "tabpanel", id: `tab-panel-${id}`, "aria-labelledby": `tab-${id}` } });
    return { id, button, box };
  });

  const row = el(
    "div",
    { className: "seg page-tabs", attrs: { role: "tablist", "aria-label": label } },
    tabs.map(({ button }) => button),
  );
  slidingPill(row);
  const body = el(
    "div",
    { className: "page-tabs-body" },
    tabs.map(({ box }) => box),
  );

  function draw(): void {
    for (const { id, button, box } of tabs) {
      const chosen = id === shown;
      button.setAttribute("aria-selected", String(chosen));
      button.tabIndex = chosen ? 0 : -1; // Tab goes to the chosen one, the arrows to the others.
      box.hidden = !chosen;
      if (chosen && panels && !box.hasChildNodes()) box.append(...panels[id].flatMap((make) => (make ? [make()] : [])));
    }
  }

  function open(id: T): void {
    const top = Number.parseFloat(getComputedStyle(body).scrollMarginTop);
    const isPast = body.getBoundingClientRect().top < top;
    shown = id;
    draw();
    if (isPast) body.scrollIntoView({ block: "start", behavior: "instant" });
  }

  function pick(id: T): void {
    if (id === shown) return;
    open(id);
    onPick(id);
  }

  row.addEventListener("keydown", (event) => {
    if (event.altKey || event.ctrlKey || event.metaKey) return; // Alt with an arrow is Back.
    const now = tabs.findIndex(({ id }) => id === shown);
    const keys: Record<string, number> = { ArrowRight: now + 1, ArrowLeft: now - 1, Home: 0, End: -1 };
    const place = keys[event.key];
    const next = place === undefined ? undefined : tabs.at(place % tabs.length); // -1 is the last.
    if (!next) return;
    event.preventDefault();
    next.button.focus({ preventScroll: true });
    pick(next.id);
  });

  draw();
  return {
    element: el("div", {}, [row, body]),
    body,
    fill(all) {
      panels = all;
      for (const { id, button, box } of tabs) {
        if (all[id].some((panel) => panel)) continue;
        button.remove();
        box.remove();
      }
      tabs = tabs.filter(({ button }) => button.isConnected);
      if (!tabs.some(({ id }) => id === shown)) shown = tabs[0]?.id ?? shown;
      draw();
    },
    open,
    shown: () => shown,
  };
}
