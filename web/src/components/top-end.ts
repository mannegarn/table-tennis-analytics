// Where the part that stays at the top of the window ends, for boxes that code places below it.
// CSS has --top-h for the same thing (shell.css), but only for when the page is scrolled.

/** In px from the top of the window: the end of the bar, or of the row with Both / Men / Women when that is lower. */
export function topEnd(): number {
  const parts = [...document.querySelectorAll(".topbar, .show-row")];
  return Math.max(0, ...parts.map((part) => part.getBoundingClientRect().bottom));
}

/** Far down a list that is drawn again: go back to where the lists start. */
export function scrollToLists(lists: HTMLElement, behavior: ScrollBehavior): void {
  const barHeight = Number.parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--top-h")) || 0;
  const start = lists.getBoundingClientRect().top + window.scrollY - barHeight - 12;
  if (window.scrollY > start) window.scrollTo({ top: start, behavior });
}
