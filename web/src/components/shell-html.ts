// The top bar, the small tabs and the footer as HTML text. The build writes them into every page
// (vite.config.ts), so they are there at the first moment, before any code runs. shell.ts then
// makes the search button and the light switch work.
//
// All text here is fixed. Nothing from the data may go in: it would run as HTML.

import { ABOUT, GROUPS, type Group, placeOf } from "./site-map";

const GITHUB_URL = "https://github.com/mannegarn/table-tennis-analytics";
const STREAMLIT_URL = "https://pingpongstats.streamlit.app/";

const SEARCH_SVG =
  '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.2"/><path d="M15.2 15.2L20.5 20.5"/></svg>';
const SUN_SVG =
  '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4.6"/>' +
  '<path fill="none" stroke-width="2.2" stroke-linecap="round" d="M12 2.5v2.3M12 19.2v2.3M2.5 12h2.3M19.2 12h2.3' +
  'M5.3 5.3l1.6 1.6M17.1 17.1l1.6 1.6M5.3 18.7l1.6-1.6M17.1 6.9l1.6-1.6"/></svg>';
const MOON_SVG =
  '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20.5 14.6A8.6 8.6 0 0 1 9.4 3.5a8.6 8.6 0 1 0 11.1 11.1z"/></svg>';

interface Here {
  /** The page itself. */
  active: string;
  /** The page that is lit up: this one, or the one it belongs to. */
  home: string;
  /** The address of the site, with a slash at the end. */
  base: string;
}

/** Marks a link to the page you are on ("page"), or to the one that page belongs to ("true"). */
function current(isHere: boolean, isPartOf: boolean): string {
  if (isHere) return ' aria-current="page"';
  return isPartOf ? ' aria-current="true"' : "";
}

function groupLink({ label, short, pages }: Group, { active, home, base }: Here): string {
  const [first] = pages;
  const lit = current(
    first?.id === active,
    pages.some(({ id }) => id === home),
  );
  const text = short
    ? `<span class="nav-full">${label}</span><span class="nav-short">${short}</span>`
    : `<span>${label}</span>`;
  return `<a href="${base}${first?.path ?? ""}"${lit}${short ? ` aria-label="${label}"` : ""}>${text}</a>`;
}

/** The small tabs of a group with more than one page. They scroll away with the page. */
function groupTabs({ label, pages }: Group, { active, home, base }: Here): string {
  if (pages.length < 2) return "";
  const links = pages.map(({ id, label: name, short, path }) => {
    const lit = current(id === active, id === home);
    // shell.css shows data-short in place of the name on phones.
    return short
      ? `<a href="${base}${path}"${lit} aria-label="${name}"><span data-short="${short}"><span>${name}</span></span></a>`
      : `<a href="${base}${path}"${lit}><span>${name}</span></a>`;
  });
  return `<nav class="subnav" aria-label="${label} pages"><div class="subnav-row">${links.join("")}</div></nav>`;
}

/** Link to another site, in a new tab. */
function outsideLink(text: string, href: string, className = ""): string {
  const name = className ? ` class="${className}"` : "";
  return `<a${name} href="${href}" target="_blank" rel="noopener">${text} ↗</a>`;
}

const SEARCH_BUTTON =
  '<button class="find-button" type="button" title="Search (press /)" aria-label="Search" aria-haspopup="dialog" ' +
  `aria-keyshortcuts="/"><span class="find-icon">${SEARCH_SVG}</span></button>`;

/** Sliding light/dark switch: sun on the left, moon on the right. */
const THEME_SWITCH =
  '<button class="theme-switch" type="button" role="switch" aria-label="Dark mode" aria-checked="true">' +
  '<span class="ts-thumb ball"></span>' +
  `<span class="ts-icon ts-sun">${SUN_SVG}</span><span class="ts-icon ts-moon">${MOON_SVG}</span></button>`;

const FOOTER =
  '<footer class="site-footer"><div class="footer-inner">' +
  "<div><div>Made by Marcus Annegarn</div><div>Not affiliated with WTT, ITTF or any league</div></div>" +
  `<div class="footer-links">${outsideLink("More stats on Streamlit", STREAMLIT_URL)}${outsideLink("GitHub", GITHUB_URL)}</div>` +
  "</div></footer>";

/** The parts above and below <main>, or null for a page that has no top bar. */
export function shellHtml(active: string, base: string): { before: string; after: string } | null {
  const place = placeOf(active);
  if (!place) return null;
  const here: Here = { active, home: place.home, base };
  // The easter egg: the ball in the logo is a link of its own, to a ball you can play.
  const ball = `<a class="brand-ball" href="${base}rally" aria-label="Play a ball"><i aria-hidden="true"></i></a>`;
  const before =
    '<header class="topbar"><a class="skip-link" href="#app">Skip to content</a>' +
    `<div class="topbar-inner${place.lists ? " with-lists" : ""}">` +
    `<div class="brand-box"><div class="brand-name">${ball}<a class="brand" href="${base}">PingPongStats</a></div>` +
    `${outsideLink("GitHub", GITHUB_URL, "brand-link")}</div>` +
    `<nav class="pages" aria-label="Pages"><div class="topnav topnav-about">${groupLink(ABOUT, here)}</div>` +
    `<div class="topnav topnav-main">${GROUPS.map((group) => groupLink(group, here)).join("")}</div></nav>` +
    // One box, as a page puts its control before the last part of the bar (gender-columns.ts).
    `<div class="bar-tools">${SEARCH_BUTTON}${THEME_SWITCH}</div></div></header>${place.group ? groupTabs(place.group, here) : ""}`;
  return { before, after: FOOTER };
}

/**
 * Resting the mouse on a link to another page of this site opens that page in the
 * background, so it is ready on the click. Chrome and Edge do this; other browsers
 * skip the rules. Left out: links that open a new tab or a window on this page, and
 * the link to the page you are on, and the ball in the logo, which is rarely meant.
 */
export function preparePages(base: string): string {
  const where = {
    and: [
      { href_matches: `${base}*` },
      { not: { selector_matches: "[target=_blank], [aria-haspopup], [aria-current=page], .skip-link, .brand-ball" } },
    ],
  };
  return JSON.stringify({ prerender: [{ where, eagerness: "moderate" }] });
}
