import { el } from "./dom";
import { registerImageCache } from "./image-cache";
import { currentTheme, onThemeChange, setTheme, type Theme } from "./theme";

type PageId = "ratings" | "h2h";

const PAGES: { id: PageId; label: string; href: string }[] = [
  { id: "ratings", label: "Ratings", href: `${import.meta.env.BASE_URL}` },
  { id: "h2h", label: "Head to head", href: `${import.meta.env.BASE_URL}h2h.html` },
];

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

/**
 * Add the shared top bar (brand, page links, theme switch) to the page.
 * Returns the bar's inner row, so a page can add its own control to it.
 */
export function mountShell(active: PageId): HTMLElement {
  registerImageCache();

  const nav = el(
    "nav",
    { className: "topnav", attrs: { "aria-label": "Pages" } },
    PAGES.map((page) =>
      el("a", {
        text: page.label,
        attrs:
          page.id === active
            ? { href: page.href, "aria-current": "page" }
            : { href: page.href },
      }),
    ),
  );

  const brand = el("a", { className: "brand", attrs: { href: PAGES[0]?.href ?? "/" } }, [
    el("i", { attrs: { "aria-hidden": "true" } }),
    el("span", { text: "PingPongStats" }),
  ]);

  const inner = el("div", { className: "topbar-inner" }, [brand, nav, themeSwitch()]);
  const header = el("header", { className: "topbar" }, [inner]);
  document.body.prepend(header);
  // The bar can grow (a page control may wrap to a second row on a phone).
  // --bar-h tells sticky parts of the page where the bar ends.
  new ResizeObserver(() => {
    document.documentElement.style.setProperty("--bar-h", `${header.offsetHeight}px`);
  }).observe(header);
  return inner;
}
