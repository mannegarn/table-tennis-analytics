// A pill that slides behind the pressed button of a button group, so a new
// choice glides across instead of jumping. The pill itself is .seg::before in
// CSS; this file only tells it where the pressed button is.

/** Put the pill part way (0 to 1) from one button to another, or null to let it go. */
export type MovePill = (from: HTMLElement, to: HTMLElement, part: number | null) => void;

/** Keep the pill under the pressed button, also after resizes and wraps. */
export function slidingPill(group: HTMLElement): MovePill {
  const place = (): void => {
    const pressed = group.querySelector<HTMLElement>('[aria-pressed="true"], [aria-selected="true"]');
    if (!pressed) return;
    // offsetLeft/Top are measured from the group (it is position: relative).
    group.style.setProperty("--pill-x", `${pressed.offsetLeft}px`);
    group.style.setProperty("--pill-y", `${pressed.offsetTop}px`);
    group.style.setProperty("--pill-w", `${pressed.offsetWidth}px`);
    group.style.setProperty("--pill-h", `${pressed.offsetHeight}px`);
    group.classList.add("has-pill");
  };

  new MutationObserver(place).observe(group, {
    subtree: true,
    attributes: true,
    attributeFilter: ["aria-pressed", "aria-selected"],
  });
  // Also covers the first layout, late-loading fonts and narrow screens.
  const resize = new ResizeObserver(place);
  resize.observe(group);
  for (const button of group.children) resize.observe(button);

  return (from, to, part) => {
    group.classList.toggle("is-dragged", part !== null);
    if (part === null) {
      place(); // Glides the last bit.
      return;
    }
    const between = (a: number, b: number): string => `${a + (b - a) * part}px`;
    group.style.setProperty("--pill-x", between(from.offsetLeft, to.offsetLeft));
    group.style.setProperty("--pill-w", between(from.offsetWidth, to.offsetWidth));
  };
}
