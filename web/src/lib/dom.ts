// Building page parts. Everything on the page is made with el() and svgIcon().

interface ElementProps {
  className?: string;
  /** Set as textContent, so data is never parsed as HTML. */
  text?: string;
  attrs?: Record<string, string>;
}

/** Small helper to build DOM elements without innerHTML. */
export function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  props: ElementProps = {},
  children: (Node | null)[] = [],
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (props.className) node.className = props.className;
  if (props.text !== undefined) node.textContent = props.text;
  for (const [name, value] of Object.entries(props.attrs ?? {})) {
    node.setAttribute(name, value);
  }
  for (const child of children) {
    if (child) node.append(child);
  }
  return node;
}

/**
 * True for a click that the browser opens as a new tab or window, or downloads (Ctrl, Cmd, Shift, Alt).
 * Code that does something of its own on a link leaves these alone.
 */
export const opensElsewhere = (event: MouseEvent): boolean =>
  event.ctrlKey || event.metaKey || event.shiftKey || event.altKey;

/**
 * A fixed icon, drawn in this code. The only place that uses innerHTML (src/structure.test.ts
 * checks that): it would run any code in the text, so never pass it something from the data.
 */
export function svgIcon(className: string, svg: string): HTMLElement {
  const icon = el("span", { className });
  icon.innerHTML = svg;
  return icon;
}
