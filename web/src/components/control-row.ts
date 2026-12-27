// A small label in front of a button group on the scoreboard, e.g. "Sort".

import { el } from "@/lib/dom";
import { fadeWhileMore } from "./scroll-row";
import "./control-row.css";

export function controlRow(label: string, control: HTMLElement): HTMLElement {
  fadeWhileMore(control);
  return el("div", { className: "control-row" }, [
    el("span", { className: "control-label", text: label, attrs: { "aria-hidden": "true" } }),
    control,
  ]);
}
