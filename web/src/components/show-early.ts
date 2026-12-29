// Both / Men / Women before the code of the page arrives.
//
// The switch is in the HTML (shell-html.ts), so it stays in place from page to page. The build writes
// pressShow() into the page as text, right after the switch: it presses the button that the page will
// start with. So it uses nothing from outside itself. The rules are those of show-choice.ts, and
// gender-columns.ts puts the working switch in the same place once the data is there.

export function pressShow(): void {
  const row = document.querySelector<HTMLElement>(".show-row");
  if (!row) return;
  const query = new URLSearchParams(location.search);
  // A page about one player has no lists of men and women.
  if ((row.dataset.unless ?? "").split(" ").some((key) => query.has(key))) {
    row.remove();
    return;
  }
  const shows = ["both", "men", "women"];
  let show = query.get("show") ?? "";
  if (!shows.includes(show)) {
    show = "both";
    const [visit] = performance.getEntriesByType("navigation") as PerformanceNavigationTiming[];
    const cameBack = visit?.type === "back_forward" || visit?.type === "reload";
    try {
      const saved = sessionStorage.getItem("pps-show") ?? "";
      if (!cameBack && !query.has("first") && shows.includes(saved)) show = saved;
    } catch {
      // Storage can be blocked. The page then starts as usual.
    }
  }
  // One list fits, so there is no Both.
  if (show === "both" && !matchMedia("(min-width: 1020px)").matches) show = "men";
  for (const button of row.querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(button.className === `show-${show}`));
  }
}
