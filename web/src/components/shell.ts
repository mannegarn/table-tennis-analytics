// Makes the top bar work. The bar, the small tabs under it and the footer are in the page from
// the start: the build writes them (shell-html.ts), and site-map.ts says which pages there are.

import { registerImageCache } from "@/lib/image-cache";
import { lessMotion } from "@/lib/motion";
import { keepPlace } from "@/lib/place";
import { currentTheme, followTheme, onThemeChange, setTheme, type Theme } from "@/lib/theme";
import { wireAboutPane } from "./about-pane";
import { fadeWhileMore } from "./scroll-row";
import { wireSearchButton } from "./search-dialog";

/** A part that the build writes into every page. */
function part<T extends Element>(selector: string): T {
  const found = document.querySelector<T>(selector);
  if (!found) throw new Error(`The page has no ${selector}`);
  return found;
}

/** The colours and the thumb follow the theme by themselves (shell.css). */
function wireThemeSwitch(button: HTMLButtonElement): void {
  const show = (theme: Theme): void => {
    button.setAttribute("aria-checked", String(theme === "dark"));
    button.title = theme === "dark" ? "Switch to light mode" : "Switch to dark mode";
  };
  show(currentTheme());
  button.addEventListener("click", () => {
    const flip = (): void => setTheme(currentTheme() === "dark" ? "light" : "dark");
    // Crossfade the whole page between themes where the browser can.
    if ("startViewTransition" in document && !lessMotion().matches) {
      document.startViewTransition(flip);
    } else {
      flip();
    }
  });
  onThemeChange(show);
}

/** The first Tab on a page: jump over the top bar. Only seen while it has the focus. */
function wireSkipLink(link: HTMLAnchorElement): void {
  link.addEventListener("click", (event) => {
    event.preventDefault(); // Keeps the address as it is: it can hold a view or a player.
    const app = document.getElementById("app");
    app?.setAttribute("tabindex", "-1");
    app?.focus();
  });
}

/** A row of links can be wider than a phone. It scrolls sideways, and the link of this page is in view. */
function wireRow(row: HTMLElement): void {
  fadeWhileMore(row);
  const current = row.querySelector<HTMLElement>("[aria-current]");
  if (current) row.scrollLeft = current.offsetLeft - (row.clientWidth - current.offsetWidth) / 2;
}

export function startShell(): void {
  registerImageCache();
  followTheme();
  keepPlace();

  const header = part<HTMLElement>(".topbar");
  wireSkipLink(part(".skip-link"));
  wireSearchButton(part(".find-button"));
  wireThemeSwitch(part(".theme-switch"));
  wireAboutPane(part(".about-pane"), header);
  for (const row of document.querySelectorAll<HTMLElement>(".topnav-main, .subnav-row")) wireRow(row);
  // The bar is higher on phones, or with larger letters.
  // --bar-h tells sticky parts of the page where the bar ends. On phones the row
  // with the name scrolls away (a negative top in shell.css), so it does not count.
  // Not offsetHeight: it rounds, and the page showed through a gap of half a pixel.
  new ResizeObserver(() => {
    document.documentElement.style.setProperty(
      "--bar-h",
      `${header.getBoundingClientRect().height + Math.min(0, Number.parseFloat(getComputedStyle(header).top) || 0)}px`,
    );
  }).observe(header);
}
