// Top bar with the page links and the light switch, and the footer. The same on every page.

import { el, svgIcon } from "@/lib/dom";
import { registerImageCache } from "@/lib/image-cache";
import { lessMotion } from "@/lib/motion";
import { keepPlace } from "@/lib/place";
import { currentTheme, followTheme, onThemeChange, setTheme, type Theme } from "@/lib/theme";
import { fadeWhileMore } from "./scroll-row";

export type PageId =
  | "ratings"
  | "h2h"
  | "players"
  | "countries"
  | "leagues"
  | "best"
  | "about"
  | "recent"
  | "records"
  | "guess"
  | "finals"
  | "event";

interface PageLink {
  id: PageId;
  label: string;
  /** Shown in the bar, where nine full names do not fit. The full one is for screen readers and on hover. */
  short?: string;
  href: string;
}

// The pages with data. About is not one of them, so it sits apart, on the left.
const PAGES: PageLink[] = [
  { id: "ratings", label: "Ratings", href: `${import.meta.env.BASE_URL}` },
  { id: "h2h", label: "Head to head", short: "H2H", href: `${import.meta.env.BASE_URL}h2h` },
  { id: "players", label: "Players", href: `${import.meta.env.BASE_URL}player` },
  { id: "countries", label: "Countries", href: `${import.meta.env.BASE_URL}countries` },
  { id: "leagues", label: "Leagues", href: `${import.meta.env.BASE_URL}leagues` },
  { id: "best", label: "Best against", short: "Best", href: `${import.meta.env.BASE_URL}best` },
  { id: "recent", label: "Last 30 days", short: "30 days", href: `${import.meta.env.BASE_URL}recent` },
  { id: "records", label: "Records", href: `${import.meta.env.BASE_URL}records` },
  { id: "guess", label: "Game", href: `${import.meta.env.BASE_URL}guess` },
];
const ABOUT: PageLink = { id: "about", label: "About", href: `${import.meta.env.BASE_URL}about` };

/** Pages without a link of their own in the top bar, and the one they belong to. */
const PART_OF: Partial<Record<PageId, PageId>> = { finals: "records", event: "about" };

const GITHUB_URL = "https://github.com/mannegarn/table-tennis-analytics";
const STREAMLIT_URL = "https://pingpongstats.streamlit.app/";

const SUN_SVG =
  '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4.6"/>' +
  '<path fill="none" stroke-width="2.2" stroke-linecap="round" d="M12 2.5v2.3M12 19.2v2.3M2.5 12h2.3M19.2 12h2.3' +
  'M5.3 5.3l1.6 1.6M17.1 17.1l1.6 1.6M5.3 18.7l1.6-1.6M17.1 6.9l1.6-1.6"/></svg>';
const MOON_SVG =
  '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20.5 14.6A8.6 8.6 0 0 1 9.4 3.5a8.6 8.6 0 1 0 11.1 11.1z"/></svg>';

/** Sliding light/dark switch: sun on the left, moon on the right. */
function themeSwitch(): HTMLButtonElement {
  const button = el(
    "button",
    {
      className: "theme-switch",
      attrs: { type: "button", role: "switch", "aria-label": "Dark mode" },
    },
    [
      el("span", { className: "ts-thumb ball" }),
      svgIcon("ts-icon ts-sun", SUN_SVG),
      svgIcon("ts-icon ts-moon", MOON_SVG),
    ],
  );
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
  return button;
}

/** Link to another site, in a new tab. */
function outsideLink(text: string, href: string, className = ""): HTMLElement {
  return el("a", { className, text: `${text} ↗`, attrs: { href, target: "_blank", rel: "noopener" } });
}

function footer(): HTMLElement {
  return el("footer", { className: "site-footer" }, [
    el("div", { className: "footer-inner" }, [
      el("div", {}, [
        el("div", { text: "Made by Marcus Annegarn" }),
        el("div", { text: "Not affiliated with WTT, ITTF or any league" }),
      ]),
      el("div", { className: "footer-links" }, [
        outsideLink("More stats on Streamlit", STREAMLIT_URL),
        outsideLink("GitHub", GITHUB_URL),
      ]),
    ]),
  ]);
}

/**
 * Resting the mouse on a link to another page of this site opens that page in the
 * background, so it is ready on the click. Chrome and Edge do this; other browsers
 * skip the rules. Left out: links that open a new tab or a window on this page, and
 * the link to the page you are on.
 */
function preparePages(): void {
  const where = {
    and: [
      { href_matches: `${import.meta.env.BASE_URL}*` },
      { not: { selector_matches: "[target=_blank], [aria-haspopup], [aria-current=page], .skip-link" } },
    ],
  };
  const rules = { prerender: [{ where, eagerness: "moderate" }] };
  document.head.append(el("script", { text: JSON.stringify(rules), attrs: { type: "speculationrules" } }));
}

/** The first Tab on a page: jump over the top bar. Only seen while it has the focus. */
function skipLink(): HTMLElement {
  const link = el("a", { className: "skip-link", text: "Skip to content", attrs: { href: "#app" } });
  link.addEventListener("click", (event) => {
    event.preventDefault(); // Keeps the address as it is: it can hold a view or a player.
    const app = document.getElementById("app");
    app?.setAttribute("tabindex", "-1");
    app?.focus();
  });
  return link;
}

/**
 * Add the shared top bar (brand, page links, theme switch) and the footer.
 * Returns the bar's inner row, so a page can add its own control to it.
 */
export function mountShell(active: PageId): HTMLElement {
  registerImageCache();
  followTheme();
  keepPlace();
  preparePages();

  const link = (page: PageLink): HTMLElement => {
    const attrs: Record<string, string> = { href: page.href };
    if (page.id === active) attrs["aria-current"] = "page";
    if (page.id === PART_OF[active]) attrs["aria-current"] = "true";
    if (!page.short) return el("a", { text: page.label, attrs });
    return el("a", { text: page.short, attrs: { ...attrs, "aria-label": page.label, title: page.label } });
  };
  const links = el("div", { className: "topnav" }, PAGES.map(link));
  fadeWhileMore(links);
  const nav = el("nav", { className: "pages", attrs: { "aria-label": "Pages" } }, [
    el("div", { className: "topnav topnav-about" }, [link(ABOUT)]),
    links,
  ]);

  const brand = el("a", { className: "brand", attrs: { href: PAGES[0]?.href ?? "/" } }, [
    el("i", { attrs: { "aria-hidden": "true" } }),
    el("span", { text: "PingPongStats" }),
  ]);

  const brandBox = el("div", { className: "brand-box" }, [brand, outsideLink("GitHub", GITHUB_URL, "brand-link")]);
  const inner = el("div", { className: "topbar-inner" }, [brandBox, nav, themeSwitch()]);
  const header = el("header", { className: "topbar" }, [skipLink(), inner]);
  document.body.prepend(header);
  // On a phone the links can be wider than the screen. The one of this page is in view.
  const current = links.querySelector<HTMLElement>("[aria-current]");
  if (current) links.scrollLeft = current.offsetLeft - (links.clientWidth - current.offsetWidth) / 2;
  document.body.append(footer());
  // The bar can grow (a page control may wrap to a second row on a phone).
  // --bar-h tells sticky parts of the page where the bar ends. On phones the row
  // with the name scrolls away (a negative top in shell.css), so it does not count.
  new ResizeObserver(() => {
    document.documentElement.style.setProperty(
      "--bar-h",
      `${header.offsetHeight + Math.min(0, Number.parseFloat(getComputedStyle(header).top) || 0)}px`,
    );
  }).observe(header);
  return inner;
}
