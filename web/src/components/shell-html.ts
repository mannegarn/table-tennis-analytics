// The top bar, the small tabs and the footer as HTML text. The build writes them into every page
// (vite.config.ts), so they are there at the first moment, before any code runs. shell.ts then
// makes the search button and the light switch work.
//
// All text here is fixed. Nothing from the data may go in, as it would run as HTML. Only the two dates of
// DataDates do, which vite.config.ts checks.

import { pressShow } from "./show-early";
import { ABOUT, GITHUB_URL, GROUPS, type Group, placeOf, STREAMLIT_URL } from "./site-map";
import { hangTrays } from "./tabs-tray";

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

/** The tray of a group, for its button. */
const trayId = ({ label }: Group): string => `tabs-${label.toLowerCase()}`;
const isMenu = ({ pages }: Group): boolean => pages.length > 1;

const CHEVRON = '<svg class="nav-chevron" viewBox="0 0 10 6" aria-hidden="true"><path d="M1 1l4 4 4-4"/></svg>';

/** A group in the top bar: a link to its only page, or a button that opens its tray (tabs-tray.ts). */
function groupLink(group: Group, { active, home, base }: Here): string {
  const { label, short, pages } = group;
  const isPartOf = pages.some(({ id }) => id === home);
  if (isMenu(group)) {
    const lit = current(false, isPartOf);
    return `<button type="button" aria-expanded="${isPartOf}" aria-controls="${trayId(group)}"${lit}><span>${label}</span>${CHEVRON}</button>`;
  }
  const [first] = pages;
  const text = short
    ? `<span class="nav-full">${label}</span><span class="nav-short">${short}</span>`
    : `<span>${label}</span>`;
  return `<a href="${base}${first?.path ?? ""}"${current(first?.id === active, isPartOf)}${short ? ` aria-label="${label}"` : ""}>${text}</a>`;
}

/** The small tabs of a group. Only those of the group of this page show from the start. */
function groupTray(group: Group, { active, home, base }: Here): string {
  const links = group.pages.map(({ id, label: name, short, path }) => {
    const lit = current(id === active, id === home);
    // shell.css shows data-short in place of the name on phones.
    return short
      ? `<a href="${base}${path}"${lit} aria-label="${name}"><span data-short="${short}"><span>${name}</span></span></a>`
      : `<a href="${base}${path}"${lit}><span>${name}</span></a>`;
  });
  const hidden = group.pages.some(({ id }) => id === home) ? "" : " hidden";
  return (
    `<nav class="subnav-tray" id="${trayId(group)}" aria-label="${group.label} pages"${hidden}>` +
    `<div class="subnav-row">${links.join("")}</div></nav>`
  );
}

/** The trays of all groups, below the bar. A page that is in none of them keeps no room for them. */
function trays(here: Here): string {
  const groups = GROUPS.filter(isMenu);
  const hasOwn = groups.some(({ pages }) => pages.some(({ id }) => id === here.home));
  return (
    `<div class="subnav${hasOwn ? "" : " is-empty"}">${TRAY_EDGE}${groups.map((group) => groupTray(group, here)).join("")}</div>` +
    `<script>(${hangTrays})();</script>`
  );
}

/** The line round a button and its tray: the part in the bar, and the part below it. tabs-tray.ts draws them. */
const TRAY_NECK =
  '<svg class="tray-neck" aria-hidden="true">' +
  '<linearGradient id="neck-fill" gradientUnits="userSpaceOnUse" x2="0"><stop/><stop offset="1"/></linearGradient>' +
  '<linearGradient id="neck-line" gradientUnits="userSpaceOnUse" x2="0"><stop/><stop offset="1"/></linearGradient><path/></svg>';
const TRAY_EDGE = '<svg class="tray-edge" aria-hidden="true"><g><path/></g></svg>';

/** A day as "2026-12-24", and as the pages show it: "24 Dec 2026". */
export interface Day {
  iso: string;
  text: string;
}

/** How new the data is. Null: not known. */
export interface DataDates {
  /** The last time matches were collected. Not when the site was built, as that adds none. */
  updated: Day | null;
  /** The day of the last rated match. */
  lastMatch: Day | null;
}

/** Link to another site, in a new tab. */
function outsideLink(text: string, href: string, className = ""): string {
  const name = className ? ` class="${className}"` : "";
  return `<a${name} href="${href}" target="_blank" rel="noopener">${text} ↗</a>`;
}

/** The menu of About: its pages, how new the data is, and the other sites. */
function aboutMenu({ active, base }: Here, { updated, lastMatch }: DataDates): string {
  const links = ABOUT.pages.map(
    ({ id, label, path }) => `<a href="${base}${path}"${current(id === active, false)}>${label}</a>`,
  );
  const date = (label: string, day: Day | null): string =>
    day ? `<div><dt>${label}</dt><dd><time datetime="${day.iso}">${day.text}</time></dd></div>` : "";
  const dates = date("Data updated", updated) + date("Last match", lastMatch);
  return (
    `<nav class="about-links" aria-label="About pages">${links.join("")}</nav>` +
    `${dates ? `<dl class="about-dates">${dates}</dl>` : ""}` +
    `<div class="about-links">${outsideLink("Streamlit site", STREAMLIT_URL)}${outsideLink("GitHub", GITHUB_URL)}</div>`
  );
}

const isAbout = ({ home }: Here): boolean => ABOUT.pages.some(({ id }) => id === home);

/**
 * About in the top bar. It opens the pane with its menu (about-pane.css). The browser does that by itself, so
 * it works before any code runs. On a wide screen the pages of About have the menu beside them all the
 * time. There, a link takes the place of the button.
 */
function aboutButton(here: Here): string {
  const button = `<button class="about-open" type="button" popovertarget="about-pane"${current(false, isAbout(here))}><span>${ABOUT.label}</span>${CHEVRON}</button>`;
  if (!isAbout(here)) return button;
  const [first] = ABOUT.pages;
  return `${button}<a class="about-home" href="${here.base}${first?.path ?? ""}"${current(first?.id === here.active, true)}>${ABOUT.label}</a>`;
}

/** The pane, and for the pages of About the same menu beside the page. */
function aboutPane(here: Here, dates: DataDates): string {
  const menu = aboutMenu(here, dates);
  return (
    '<div class="about-pane" id="about-pane" popover>' +
    // Over the rest of the page, so a tap beside the menu closes it and presses nothing else.
    '<button class="about-shade" type="button" tabindex="-1" aria-label="Close" popovertarget="about-pane" popovertargetaction="hide"></button>' +
    `<div class="about-panel">${menu}</div></div>` +
    (isAbout(here) ? `<div class="about-side"><div>${menu}</div></div>` : "")
  );
}

const SEARCH_BUTTON =
  '<button class="find-button" type="button" title="Search (press /)" aria-label="Search" aria-haspopup="dialog" ' +
  `aria-keyshortcuts="/"><span class="find-icon">${SEARCH_SVG}</span></button>`;

/** Sliding light/dark switch: sun on the left, moon on the right. */
const THEME_SWITCH =
  '<button class="theme-switch" type="button" role="switch" aria-label="Dark mode" aria-checked="true">' +
  '<span class="ts-thumb ball"></span>' +
  `<span class="ts-icon ts-sun">${SUN_SVG}</span><span class="ts-icon ts-moon">${MOON_SVG}</span></button>`;

/**
 * Both / Men / Women, the same as gender-columns.ts makes. show-early.ts presses the right one. It comes
 * after the small tabs, as it does on smaller screens. On a wide one shell.css puts it in the top bar.
 */
function showRow(unless: readonly string[]): string {
  const buttons = [
    ["both", "Both"],
    ["men", "Men"],
    ["women", "Women"],
  ].map(
    ([key, label]) => `<button class="show-${key}" type="button" aria-pressed="${key === "both"}">${label}</button>`,
  );
  return (
    `<div class="show-row"${unless.length > 0 ? ` data-unless="${unless.join(" ")}"` : ""}><div class="show-toggle">` +
    `<div class="seg" role="group" aria-label="Which list">${buttons.join("")}</div></div></div>` +
    `<script>(${pressShow})();</script>`
  );
}

const FOOTER =
  '<footer class="site-footer"><div class="footer-inner">' +
  "<div><div>Made by Marcus Annegarn</div><div>Not affiliated with WTT, ITTF or any league</div></div>" +
  `<div class="footer-links">${outsideLink("More stats on Streamlit", STREAMLIT_URL)}${outsideLink("GitHub", GITHUB_URL)}</div>` +
  "</div></footer>";

/** The parts above and below <main>, or null for a page that has no top bar. */
export function shellHtml(active: string, base: string, dates: DataDates): { before: string; after: string } | null {
  const place = placeOf(active);
  if (!place) return null;
  const here: Here = { active, home: place.home, base };
  // The easter egg: the ball in the logo is a link of its own, to a ball you can play.
  const ball = `<a class="brand-ball" href="${base}rally" aria-label="Play a ball"><i aria-hidden="true"></i></a>`;
  const before =
    '<header class="topbar"><a class="skip-link" href="#app">Skip to content</a>' +
    '<div class="topbar-inner">' +
    `<div class="brand-box"><div class="brand-name">${ball}<a class="brand" href="${base}">PingPongStats</a></div>` +
    `${outsideLink("GitHub", GITHUB_URL, "brand-link")}</div>` +
    `<nav class="pages" aria-label="Pages"><div class="topnav topnav-about">${aboutButton(here)}</div>` +
    `<div class="topnav topnav-main">${GROUPS.map((group) => groupLink(group, here)).join("")}</div></nav>` +
    `<div class="bar-tools">${SEARCH_BUTTON}${THEME_SWITCH}</div></div>${TRAY_NECK}</header>` +
    `${aboutPane(here, dates)}${trays(here)}${place.lists ? showRow(place.listsUnless) : ""}`;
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
