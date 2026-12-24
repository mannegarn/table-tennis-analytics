// A row that can be wider than a phone screen and then scrolls sideways.
// An end that hides more fades out, so it is clear that there is more.

import "./scroll-row.css";

export function fadeWhileMore(row: HTMLElement): void {
  const update = (): void => {
    row.classList.toggle("has-before", row.scrollLeft > 4);
    row.classList.toggle("has-more", row.scrollLeft + row.clientWidth < row.scrollWidth - 4);
  };
  row.addEventListener("scroll", update, { passive: true });
  new ResizeObserver(update).observe(row);
}
