import { el } from "./dom";
import { registerImageCache } from "./image-cache";
import { keepPlace } from "./place";
import { currentTheme, followTheme, onThemeChange, setTheme, type Theme } from "./theme";

type PageId = "ratings" | "h2h" | "players" | "about" | "recent";

interface PageLink {
  id: PageId;
  label: string;
  /** Used on phones, where the full label does not fit. */
  short?: string;
  href: string;
}

// The pages with data. About is not one of them, so it sits apart, on the left.
const PAGES: PageLink[] = [
  { id: "ratings", label: "Ratings", href: `${import.meta.env.BASE_URL}` },
  { id: "h2h", label: "Head to head", short: "H2H", href: `${import.meta.env.BASE_URL}h2h.html` },
  { id: "players", label: "Players", href: `${import.meta.env.BASE_URL}player.html` },
  { id: "recent", label: "Last 30 days", short: "30 days", href: `${import.meta.env.BASE_URL}recent.html` },
];
const ABOUT: PageLink = { id: "about", label: "About", href: `${import.meta.env.BASE_URL}about.html` };

const GITHUB_URL = "https://github.com/mannegarn/table-tennis-analytics";
const STREAMLIT_URL = "https://pingpongstats.streamlit.app/";

// Links that open another page of this site in the same tab.
const PAGE_LINKS = ".topnav a:not([aria-current]), .brand, .top-player, .matchup, .rival-list a, .pl-links a, .pl-matches a, .pop-link, .recent-link";

// Fixed icons (no data in them), so innerHTML is safe here.
const SUN_SVG =
  '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4.6"/>' +
  '<path fill="none" stroke-width="2.2" stroke-linecap="round" d="M12 2.5v2.3M12 19.2v2.3M2.5 12h2.3M19.2 12h2.3' +
  'M5.3 5.3l1.6 1.6M17.1 17.1l1.6 1.6M5.3 18.7l1.6-1.6M17.1 6.9l1.6-1.6"/></svg>';
const MOON_SVG =
  '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20.5 14.6A8.6 8.6 0 0 1 9.4 3.5a8.6 8.6 0 1 0 11.1 11.1z"/></svg>';

function icon(className: string, svg: string): HTMLElement {
  const span = el("span", { className: `ts-icon ${className}` });
  span.innerHTML = svg;
  return span;
}

/** Sliding light/dark switch: sun on the left, moon on the right. */
function themeSwitch(): HTMLButtonElement {
  const button = el(
    "button",
    {
      className: "theme-switch",
      attrs: { type: "button", role: "switch", "aria-label": "Dark mode" },
    },
    [el("span", { className: "ts-thumb" }), icon("ts-sun", SUN_SVG), icon("ts-moon", MOON_SVG)],
  );
  const show = (theme: Theme): void => {
    button.setAttribute("aria-checked", String(theme === "dark"));
    button.title = theme === "dark" ? "Switch to light mode" : "Switch to dark mode";
  };
  show(currentTheme());
  button.addEventListener("click", () => {
    const flip = (): void => setTheme(currentTheme() === "dark" ? "light" : "dark");
    // Crossfade the whole page between themes where the browser can.
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    if ("startViewTransition" in document && !calm) {
      document.startViewTransition(flip);
    } else {
      flip();
    }
  });
  onThemeChange(show);
  return button;
}

/** "Loading…" line with a bouncing ball (styled in tt-theme.css). */
export function loadingMessage(text: string): HTMLElement {
  return el("p", { className: "lead loading", attrs: { role: "status" } }, [
    el("span", { className: "bounce-ball", attrs: { "aria-hidden": "true" } }),
    el("span", { text }),
  ]);
}

/** Plain user-facing error note with an optional Retry button. */
export function errorNotice(message: string, onRetry?: () => void): HTMLElement {
  const children: HTMLElement[] = [el("p", { text: message })];
  if (onRetry) {
    const retry = el("button", { className: "btn", text: "Try again", attrs: { type: "button" } });
    retry.addEventListener("click", onRetry);
    children.push(retry);
  }
  return el("div", { className: "note error-notice", attrs: { role: "alert" } }, children);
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
 * Resting the mouse on a page link opens that page in the background, so it is
 * ready on the click. Chrome and Edge do this; other browsers skip the rules.
 */
function preparePages(): void {
  const rules = { prerender: [{ where: { selector_matches: PAGE_LINKS }, eagerness: "moderate" }] };
  document.head.append(el("script", { text: JSON.stringify(rules), attrs: { type: "speculationrules" } }));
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
    if (!page.short) return el("a", { text: page.label, attrs });
    return el("a", { attrs: { ...attrs, "aria-label": page.label } }, [
      el("span", { className: "nav-long", text: page.label }),
      el("span", { className: "nav-short", text: page.short }),
    ]);
  };
  const nav = el("nav", { className: "pages", attrs: { "aria-label": "Pages" } }, [
    el("div", { className: "topnav topnav-about" }, [link(ABOUT)]),
    el("div", { className: "topnav" }, PAGES.map(link)),
  ]);

  const brand = el("a", { className: "brand", attrs: { href: PAGES[0]?.href ?? "/" } }, [
    el("i", { attrs: { "aria-hidden": "true" } }),
    el("span", { text: "PingPongStats" }),
  ]);

  const brandBox = el("div", { className: "brand-box" }, [brand, outsideLink("GitHub", GITHUB_URL, "brand-link")]);
  const inner = el("div", { className: "topbar-inner" }, [brandBox, nav, themeSwitch()]);
  const header = el("header", { className: "topbar" }, [inner]);
  document.body.prepend(header);
  document.body.append(footer());
  // The bar can grow (a page control may wrap to a second row on a phone).
  // --bar-h tells sticky parts of the page where the bar ends. On phones the row
  // with the name scrolls away (a negative top in base.css), so it does not count.
  new ResizeObserver(() => {
    document.documentElement.style.setProperty("--bar-h", `${header.offsetHeight + Math.min(0, Number.parseFloat(getComputedStyle(header).top) || 0)}px`);
  }).observe(header);
  return inner;
}
