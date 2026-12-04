// A pill that slides behind the pressed button of a button group, so a new
// choice glides across instead of jumping. The pill itself is .seg::before in
// CSS; this file only tells it where the pressed button is.

/** Keep the pill under the pressed button, also after resizes and wraps. */
export function slidingPill(group: HTMLElement): void {
  const place = (): void => {
    const pressed = group.querySelector<HTMLElement>('[aria-pressed="true"]');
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
    attributeFilter: ["aria-pressed"],
  });
  // Also covers the first layout, late-loading fonts and narrow screens.
  const resize = new ResizeObserver(place);
  resize.observe(group);
  for (const button of group.children) resize.observe(button);
}
