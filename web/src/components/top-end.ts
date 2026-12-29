// Where the part that stays at the top of the window ends, for boxes that code places below it.
// CSS has --top-h for the same thing (shell.css), but only for when the page is scrolled.

/** In px from the top of the window: the end of the bar, or of the row with Both / Men / Women when that is lower. */
export function topEnd(): number {
  const parts = [...document.querySelectorAll(".topbar, .show-row")];
  return Math.max(0, ...parts.map((part) => part.getBoundingClientRect().bottom));
}
