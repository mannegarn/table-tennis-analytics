// An on/off switch with a label beside it. The look is in styles/base.css.

import { el } from "@/lib/dom";

/** onChange gets the new value. */
export function switchControl(label: string, checked: boolean, onChange: (on: boolean) => void): HTMLElement {
  const input = el("input", { attrs: { type: "checkbox", role: "switch" } });
  input.checked = checked;
  input.addEventListener("change", () => onChange(input.checked));
  return el("label", { className: "switch" }, [
    input,
    el("span", { className: "switch-track", attrs: { "aria-hidden": "true" } }),
    el("span", { text: label }),
  ]);
}
