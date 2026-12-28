// The way out of this page: a fade to the colour of the About page, then that page.

import { loadPageText } from "@/data/load";
import { el } from "@/lib/dom";
import { savingData } from "@/lib/saving-data";

export const ABOUT = `${import.meta.env.BASE_URL}about`;

/**
 * Get the About page ready in the background, so it is there when the ball is gone. Chrome and
 * Edge build the whole page, with its data, and only have to show it. The others put its files
 * in their cache.
 */
export function prepareAbout(): void {
  if (savingData()) return;
  if (HTMLScriptElement.supports?.("speculationrules")) {
    const rules = { prerender: [{ urls: [ABOUT], eagerness: "immediate" }] };
    document.head.append(el("script", { text: JSON.stringify(rules), attrs: { type: "speculationrules" } }));
  } else {
    // An error does not matter here: the page then loads as usual.
    fetchAbout().catch(() => undefined);
  }
}

/** Fetch the page, and then every file that its <head> asks for. */
async function fetchAbout(): Promise<void> {
  const page = new DOMParser().parseFromString(await loadPageText("about"), "text/html");
  const links = page.head.querySelectorAll<HTMLLinkElement | HTMLScriptElement>(
    'link[rel="stylesheet"], link[rel="modulepreload"], link[rel="preload"], script[src]',
  );
  for (const link of links) {
    const href = link.getAttribute("href") ?? link.getAttribute("src") ?? "";
    const attrs: Record<string, string> =
      link.getAttribute("rel") === "stylesheet"
        ? { rel: "preload", as: "style" }
        : link.getAttribute("rel") === "preload"
          ? { rel: "preload", as: link.getAttribute("as") ?? "" }
          : { rel: "modulepreload" };
    document.head.append(el("link", { attrs: { ...attrs, href, crossorigin: "" } }));
  }
}

/**
 * Open the About page in place of this one. Back then returns to the page where the visitor
 * found the ball, not to a second shot.
 */
export function openAbout(): void {
  location.replace(ABOUT);
}

/** Fade the picture out, then open the About page. */
export function fadeToAbout(app: HTMLElement, milliseconds: number): void {
  const theme = document.documentElement.dataset.nextTheme ?? "dark";
  const cover = el("div", { className: "rally-cover", attrs: { "data-theme": theme, "aria-hidden": "true" } });
  app.append(cover);
  // Not a CSS transition: base.css turns those off for people who ask for less motion, and a fade is fine for them.
  cover.animate({ opacity: [0, 1] }, { duration: milliseconds, easing: "ease-in-out", fill: "forwards" });
  // A timer, because an animation does not end in a tab that is hidden.
  setTimeout(openAbout, milliseconds);
}
