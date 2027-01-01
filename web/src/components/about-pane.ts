// The pane that About opens over the page, on the left (a drop-down on computers): the pages of About, how new the data is, and the
// other sites. The build writes it into every page (shell-html.ts), and the browser opens and closes it:
// it is a popover, so Escape and a second tap on About close it, and so does the dark layer beside it.
// How it looks: about-pane.css, which is part of styles/index.css.
//
// It hangs below the top bar, so About stays in view. CSS cannot know where the bar ends, as on phones
// its first row scrolls away. That is all this file is for.

export function wireAboutPane(pane: HTMLElement, bar: HTMLElement): void {
  const trigger = bar.querySelector<HTMLButtonElement>(".about-open");
  const place = (): void => pane.style.setProperty("--pane-top", `${bar.getBoundingClientRect().bottom}px`);
  const isOpen = (): boolean => pane.matches(":popover-open");
  const follow = (): void => {
    if (isOpen()) place();
  };
  pane.addEventListener("beforetoggle", ({ newState }) => {
    const opening = newState === "open";
    trigger?.setAttribute("aria-expanded", String(opening));
    if (opening) place();
  });
  addEventListener("scroll", follow, { passive: true });
  addEventListener("resize", follow);
  // Back can bring the page as it was left, with the pane open.
  addEventListener("pageshow", ({ persisted }) => {
    if (persisted && isOpen()) pane.hidePopover();
  });
}
