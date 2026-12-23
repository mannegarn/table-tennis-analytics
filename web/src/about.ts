// About page: how the ratings work, a table of the leagues that are covered,
// and a list of every event and league season that you can search.
//
// All numbers come from about.json. League names and flags: src/leagues.ts.

import "./styles/base.css";
import "./styles/about.css";
import "./styles/tt-theme.css";

import { loadAbout } from "./data";
import { el } from "./dom";
import {
  countText,
  filterList,
  firstAndLatest,
  formatDates,
  formatDay,
  leagueCoverage,
  listEvents,
  viewFromQuery,
  viewToQuery,
  type Coverage,
  type LeagueCoverage,
  type Listing,
  type ListingType,
} from "./events-view";
import { createGlobe } from "./globe";
import { winChance } from "./glicko";
import { leagueOf } from "./leagues";
import { errorNotice, loadingMessage, mountShell } from "./shell";
import { orderButton, scrollBox } from "./scroll-table";
import { slidingPill } from "./sliding-pill";
import type { AboutData, Accuracy } from "./types";

/** The ± of both players in the example. About what top players have. */
const EXAMPLE_RD = 75;

// Fixed icons (no data in them), so innerHTML is safe.
const GLOBE_SVG =
  '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/>' +
  '<path d="M3 12h18M12 3c3 2.6 4.2 5.6 4.2 9s-1.2 6.4-4.2 9c-3-2.6-4.2-5.6-4.2-9s1.2-6.4 4.2-9z"/></svg>';
const ARROW_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg>';

const number = (n: number): string => n.toLocaleString("en-GB");
const sum = (rows: LeagueCoverage[], pick: (row: LeagueCoverage) => number): number =>
  rows.reduce((total, row) => total + pick(row), 0);

// ---------- Header ----------

function hero(data: AboutData, rows: LeagueCoverage[]): HTMLElement {
  const tile = (value: string, label: string): HTMLElement =>
    el("div", { className: "score-tile" }, [
      el("strong", { className: "num", text: value }),
      el("span", { text: label }),
    ]);
  const years = data.events.map((e) => e.start.slice(0, 4)).sort();
  return el("section", { className: "table-hero" }, [
    el("h1", { text: "About PingPongStats" }),
    el("div", { className: "controls about-score" }, [
      tile(number(sum(rows, (r) => r.total)), "matches"),
      tile(number(data.rated_players), "rated players"),
      tile(number(sum(rows, (r) => r.events + r.seasons)), "events and seasons"),
      tile(`${years[0] ?? ""}–${years.at(-1) ?? ""}`, "years covered"),
    ]),
  ]);
}

// ---------- Ratings ----------

/** Slider: the rating gap between two players, and the win chance it means. */
function chanceDemo(): HTMLElement {
  const slider = el("input", {
    attrs: { type: "range", min: "0", max: "500", step: "10", value: "150", id: "gap" },
  });
  const gapText = el("strong", { className: "num" });
  const higher = el("strong", { className: "num" });
  const lower = el("strong", { className: "num" });
  const fill = el("i");
  const show = (): void => {
    const gap = Number(slider.value);
    const chance = Math.round(winChance(1500 + gap, EXAMPLE_RD, 1500, EXAMPLE_RD) * 100);
    gapText.textContent = `${gap} points`;
    higher.textContent = `${chance}%`;
    lower.textContent = `${100 - chance}%`;
    fill.style.width = `${chance}%`;
    slider.setAttribute("aria-valuetext", `${gap} points, ${chance}% to win`);
    slider.style.setProperty("--at", `${gap / 5}%`);
  };
  slider.addEventListener("input", show);
  show();
  return el("div", { className: "chance panel" }, [
    el("div", { className: "chance-row" }, [
      el("label", { text: "Rating difference", attrs: { for: "gap" } }),
      gapText,
    ]),
    slider,
    el("div", { className: "chance-row chance-result" }, [
      el("span", {}, [higher, el("span", { text: "Higher rated player wins" })]),
      el("span", {}, [lower, el("span", { text: "Lower rated player wins" })]),
    ]),
    el("div", { className: "chance-bar", attrs: { "aria-hidden": "true" } }, [fill]),
    el("p", { className: "fine", text: `Example with both players at ±${EXAMPLE_RD}.` }),
  ]);
}

function ratings(): HTMLElement {
  const point = (title: string, text: string): HTMLElement =>
    el("li", {}, [el("h3", { text: title }), el("p", { text })]);
  return el("section", { className: "about-section", attrs: { id: "ratings" } }, [
    el("h2", { text: "How ratings work" }),
    el("div", { className: "ratings-grid" }, [
      el("div", {}, [
        el("ul", { className: "points" }, [
          point(
            "Wins and losses",
            "Every player starts at 1500. A win raises the rating and a loss lowers it. Beating a higher rated player raises it more than beating a lower rated one.",
          ),
          point(
            "The ± number",
            "This shows how uncertain a rating is. It gets smaller as a player plays more matches, and grows larger over time when the player is inactive.",
          ),
          point(
            "Which matches count",
            "All the competitions below count towards the same rating. Men and women are rated separately. The dataset contains senior singles matches (including team events) from 2021 onward.",
          ),
        ]),
        el("p", { className: "fine" }, [
          document.createTextNode("Ratings are calculated with "),
          el("a", { text: "Glicko-2", attrs: { href: "https://www.glicko.net/glicko.html", rel: "noopener" } }),
          document.createTextNode(", a method by Mark Glickman."),
        ]),
      ]),
      chanceDemo(),
    ]),
  ]);
}

// ---------- Accuracy ----------

const percent = (n: number): string => `${n.toFixed(1)}%`;

/** One row per band: a bar for how often favourites won, a line for what was expected. */
function accuracyChart(accuracy: Accuracy): HTMLElement {
  const rows = accuracy.bands.map((band) =>
    el("tr", {}, [
      el("th", { attrs: { scope: "row" } }, [
        el("span", { text: `${band.from} to ${band.to}%` }),
        el("small", { text: `${number(band.matches)} matches` }),
      ]),
      el("td", { className: "acc-plot", attrs: { "aria-hidden": "true" } }, [
        el("div", { className: "acc-track", attrs: { style: `--won: ${band.won}%; --expected: ${band.expected}%` } }, [
          el("i"),
          el("b"),
        ]),
      ]),
      el("td", { className: "num", text: percent(band.expected) }),
      el("td", { className: "num acc-won", text: percent(band.won) }),
    ]),
  );
  const head = (text: string, key: string): HTMLElement =>
    el("th", { attrs: { scope: "col" } }, [el("i", { className: `acc-key ${key}` }), document.createTextNode(text)]);
  return el("div", { className: "accuracy panel" }, [
    el("table", {}, [
      el("thead", {}, [
        el("tr", {}, [
          el("th", { text: "Favourite's chance", attrs: { scope: "col" } }),
          el("td", { className: "acc-plot", attrs: { "aria-hidden": "true" } }),
          head("Expected", "is-line"),
          head("Won", "is-bar"),
        ]),
      ]),
      el("tbody", {}, rows),
    ]),
  ]);
}

function accuracySection(accuracy: Accuracy): HTMLElement {
  const point = (title: string, text: string): HTMLElement =>
    el("li", {}, [el("h3", { text: title }), el("p", { text })]);
  const strong = accuracy.bands.find((band) => band.from === 80);
  return el("section", { className: "about-section", attrs: { id: "accuracy" } }, [
    el("h2", { text: "How accurate the ratings are" }),
    el("div", { className: "ratings-grid" }, [
      el("div", {}, [
        el("ul", { className: "points" }, [
          point(
            "Expected and actual wins",
            `Before every match, the ratings give each player a chance to win, based only on earlier matches. The favourite was expected to win ${percent(accuracy.expected)} of ${number(accuracy.matches)} matches, and won ${percent(accuracy.won)}.`,
          ),
          point(
            "How to read the chart",
            "Matches are grouped by the favourite's chance. The bar shows how often favourites won, and the line shows what was expected. The closer they are, the better the ratings.",
          ),
          strong
            ? point(
                "Upsets",
                `Favourites with a chance of 80 to 90% still lost ${percent(100 - strong.won)} of their matches. The ratings only use results, so they do not know about injuries or how two playing styles match up.`,
              )
            : null,
        ]),
        el("p", {
          className: "fine",
          text: `Not included: ${number(accuracy.left_out)} matches where both players had the same chance or nobody won.`,
        }),
      ]),
      accuracyChart(accuracy),
    ]),
  ]);
}

// ---------- What is covered ----------

function flag(code: string | null): HTMLElement {
  if (code === null) {
    const icon = el("span", { className: "flag-globe" });
    icon.innerHTML = GLOBE_SVG;
    return icon;
  }
  if (code === "") return el("span");
  // No crossorigin here: flagcdn does not allow it for the EU flag, which
  // would then not load at all.
  return el("img", {
    className: "flag",
    attrs: { src: `https://flagcdn.com/w80/${code}.png`, alt: "", width: "32", height: "24" },
  });
}

/** The cells after the name: years, events, then matches. */
function cells(c: Coverage): HTMLElement[] {
  const matches = (label: string, n: number, className = "num"): HTMLElement =>
    el("td", { className, text: n === 0 ? "–" : number(n), attrs: { "data-label": label } });
  return [
    el("td", { className: "covers" }, [
      el("span", { text: c.covers }),
      c.laterStart ? el("small", { text: c.laterStart }) : null,
    ]),
    el("td", { className: "count", text: countText(c) }),
    matches("Men", c.men),
    matches("Women", c.women),
    matches("Total", c.total, "num total"),
  ];
}

/** A league's row, with a button that opens a row for each of its competitions. */
function leagueGroup(row: LeagueCoverage): HTMLElement {
  const { league, competitions } = row;
  const name = el("th", { attrs: { scope: "row" } }, [
    el("span", { className: "league-name" }, [
      flag(league.flag),
      el("span", { className: "league-text" }, [
        el("b", { text: league.name }),
        league.about ? el("small", { text: league.about }) : null,
      ]),
    ]),
  ]);
  // One competition only: opening the row would just repeat it.
  if (competitions.length < 2) {
    return el("tbody", { className: "league-group" }, [
      el("tr", { className: "league-row" }, [name, ...cells(row), el("td", { className: "open-cell" })]),
    ]);
  }

  const label = el("span");
  const arrow = el("span", { className: "arrow" });
  arrow.innerHTML = ARROW_SVG;
  const button = el("button", { className: "open-btn", attrs: { type: "button" } }, [label, arrow]);
  const main = el("tr", { className: "league-row can-open" }, [
    name,
    ...cells(row),
    el("td", { className: "open-cell" }, [button]),
  ]);
  const inner = competitions.map((c) =>
    el("tr", { className: "competition-row" }, [
      el("th", { text: c.name, attrs: { scope: "row" } }),
      ...cells(c),
      el("td", { className: "open-cell" }),
    ]),
  );
  const group = el("tbody", { className: "league-group" }, [main, ...inner]);

  const setOpen = (open: boolean): void => {
    group.classList.toggle("is-open", open);
    for (const line of inner) line.hidden = !open;
    label.textContent = open ? "Hide" : "Details";
    button.setAttribute("aria-expanded", String(open));
    button.setAttribute("aria-label", `${open ? "Hide" : "Show"} the competitions in ${league.name}`);
  };
  setOpen(false);
  // The whole row is the target. The button is there for keyboards and screen readers.
  main.addEventListener("click", () => setOpen(!group.classList.contains("is-open")));
  return group;
}

/** Small box with the first and the latest event. */
function eventRange(list: Listing[], latestMatch: string | null): HTMLElement | null {
  const range = firstAndLatest(list, latestMatch);
  if (!range) return null;
  const part = (label: string, event: Listing): HTMLElement =>
    el("div", {}, [
      el("dt", { text: label }),
      el("dd", {}, [el("b", { text: event.name }), el("small", { text: formatDates(event.start, event.end) })]),
    ]);
  return el("dl", { className: "panel event-range" }, [part("First event", range[0]), part("Latest event", range[1])]);
}

function covered(data: AboutData, rows: LeagueCoverage[], list: Listing[]): HTMLElement {
  // Orange dots: host countries of tour events. Blue dots: national leagues.
  const hosts = new Map<string, number>();
  for (const e of data.events) {
    if (e.iso && !leagueOf(e.league).place) hosts.set(e.iso, (hosts.get(e.iso) ?? 0) + 1);
  }
  const leagues = rows.flatMap((r) => (r.league.place ? [r.league.place] : []));
  const heading = (text: string, className = ""): HTMLElement =>
    el("th", { className, text, attrs: { scope: "col" } });
  const upTo = data.latest_match_date ? `, up to ${formatDay(data.latest_match_date)}` : "";

  return el("section", { className: "about-section", attrs: { id: "covered" } }, [
    el("div", { className: "covered-head" }, [
      el("div", {}, [
        el("h2", { text: "What is covered" }),
        el("p", { className: "fine", text: `Singles matches${upTo}. Open Details to see each competition.` }),
        el("p", { className: "globe-key" }, [
          el("span", { className: "key-event", text: "Events" }),
          el("span", { className: "key-league", text: "National leagues" }),
        ]),
      ]),
      eventRange(list, data.latest_match_date),
      createGlobe(hosts, leagues, "Globe showing where events and national leagues are played"),
    ]),
    el("div", { className: "panel covered-table" }, [
      el("table", {}, [
        el("thead", {}, [
          el("tr", {}, [
            heading("Competition"),
            heading("Years"),
            heading("Events"),
            heading("Men's matches", "num"),
            heading("Women's matches", "num"),
            heading("Total", "num"),
            el("td", { className: "open-cell" }),
          ]),
        ]),
        ...rows.map(leagueGroup),
      ]),
    ]),
  ]);
}

// ---------- Every event and season ----------

function listRow(item: Listing, latestMatch: string | null): HTMLElement {
  const matches = (label: string, n: number, className = "num"): HTMLElement =>
    el("td", { className, text: n === 0 ? "–" : number(n), attrs: { "data-label": label } });
  // Most names already say the competition, such as "WTT Feeder Gdansk 2026".
  const competition = item.name.includes(item.competition) ? "" : item.competition;
  const about = [competition, item.place].filter(Boolean).join(" · ");
  return el("tr", {}, [
    el("th", { attrs: { scope: "row" } }, [
      el("span", { className: "league-name" }, [
        flag(item.flag),
        el("span", { className: "league-text" }, [
          el("b", { text: item.name }),
          about ? el("small", { text: about }) : null,
        ]),
      ]),
    ]),
    el("td", { className: "covers" }, [
      el("span", { text: formatDates(item.start, item.end) }),
      latestMatch !== null && item.end > latestMatch ? el("small", { text: "In progress" }) : null,
    ]),
    el("td", { className: "count" }, [
      el("span", { className: `tag ${item.type}`, text: item.type === "season" ? "League season" : "Event" }),
    ]),
    matches("Men", item.men),
    matches("Women", item.women),
    matches("Total", item.men + item.women, "num total"),
  ]);
}

function eventList(data: AboutData, rows: LeagueCoverage[], list: Listing[]): HTMLElement {
  const view = viewFromQuery(location.search, list);

  const search = el("input", {
    className: "event-search",
    attrs: {
      type: "search",
      placeholder: "Search by name, city, country or year",
      "aria-label": "Search events and league seasons",
      autocomplete: "off",
    },
  });
  search.value = view.query;

  // Events or league seasons.
  const types: [ListingType | null, string][] = [
    [null, "All"],
    ["event", "Events"],
    ["season", "League seasons"],
  ];
  const typeButtons = types.map(([type, label]) => {
    const button = el("button", { text: label, attrs: { type: "button" } });
    button.addEventListener("click", () => {
      view.type = type;
      changed();
    });
    return button;
  });
  const typeToggle = el("div", { className: "seg", attrs: { role: "group", "aria-label": "Events or seasons" } }, typeButtons);
  slidingPill(typeToggle);

  // One menu for the leagues and what is inside them.
  const choices: { league: string | null; competition: string | null }[] = [{ league: null, competition: null }];
  const option = (text: string, league: string, competition: string | null): HTMLElement =>
    el("option", { text, attrs: { value: String(choices.push({ league, competition }) - 1) } });
  const menu = el("select", { className: "event-menu", attrs: { "aria-label": "Competition" } }, [
    el("option", { text: "All competitions", attrs: { value: "0" } }),
    ...rows.map(({ league, competitions }) => {
      if (competitions.length < 2) return option(league.name, league.name, null);
      return el("optgroup", { attrs: { label: league.name } }, [
        option(`All of ${league.name}`, league.name, null),
        ...competitions.map((c) => option(c.name, league.name, c.name)),
      ]);
    }),
  ]);
  const picked = choices.findIndex((c) => c.league === view.league && c.competition === view.competition);
  menu.value = String(Math.max(picked, 0));

  const summary = el("p", { className: "fine event-summary", attrs: { "aria-live": "polite" } });
  const body = el("tbody");

  function draw(): void {
    const found = filterList(list, view);
    const men = found.reduce((total, l) => total + l.men, 0);
    const women = found.reduce((total, l) => total + l.women, 0);
    summary.textContent =
      found.length === 0
        ? "Nothing found. Try a city, country or year."
        : `${number(found.length)} found, with ${number(men)} men's and ${number(women)} women's matches.`;
    body.replaceChildren(...found.map((l) => listRow(l, data.latest_match_date)));
    panel.hidden = found.length === 0;
    box.scrollTop = 0;
  }

  function changed(): void {
    typeButtons.forEach((button, i) => button.setAttribute("aria-pressed", String(types[i]?.[0] === view.type)));
    draw();
    const query = viewToQuery(view);
    history.replaceState(history.state, "", `${location.pathname}${query ? `?${query}` : ""}${location.hash}`);
  }

  search.addEventListener("input", () => {
    view.query = search.value;
    changed();
  });
  menu.addEventListener("change", () => {
    const choice = choices[Number(menu.value)];
    view.league = choice?.league ?? null;
    view.competition = choice?.competition ?? null;
    changed();
  });
  const heading = (text: string, className = ""): HTMLElement =>
    el("th", { className, text, attrs: { scope: "col" } });
  const table = el("table", {}, [
    el("thead", {}, [
      el("tr", {}, [
        heading("Name"),
        heading("Dates"),
        heading("Type"),
        heading("Men's matches", "num"),
        heading("Women's matches", "num"),
        heading("Total", "num"),
      ]),
    ]),
    body,
  ]);
  const box = scrollBox(table, "Events and league seasons");
  const panel = el("div", { className: "panel covered-table event-table" }, [box]);
  const order = orderButton(view.firstToLast, (firstToLast) => {
    view.firstToLast = firstToLast;
    changed();
  });
  changed();

  return el("section", { className: "about-section", attrs: { id: "events" } }, [
    el("h2", { text: "Events and league seasons" }),
    el("div", { className: "event-tools" }, [search, menu, typeToggle, order]),
    summary,
    panel,
  ]);
}

// ---------- Page ----------

function renderPage(app: HTMLElement, data: AboutData): void {
  const rows = leagueCoverage(data.events);
  const list = listEvents(data.events);
  app.replaceChildren(
    hero(data, rows),
    ratings(),
    accuracySection(data.accuracy),
    covered(data, rows, list),
    eventList(data, rows, list),
  );
  // The sections did not exist when the browser looked for the # part of a link.
  if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
}

function start(): void {
  mountShell("about");
  const app = document.querySelector<HTMLElement>("#app");
  if (!app) return;
  app.classList.add("about");

  async function load(): Promise<void> {
    if (!app) return;
    app.replaceChildren(loadingMessage("Loading…"));
    try {
      renderPage(app, await loadAbout());
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      app.replaceChildren(errorNotice(message, () => void load()));
    }
  }

  void load();
}

start();
