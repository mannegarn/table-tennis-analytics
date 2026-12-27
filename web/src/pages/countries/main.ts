// Entry of the "Countries" page (countries.html): the countries by the level of their players,
// men and women apart. A country opens its players on the Ratings page. The sums: country-list.ts.

import "@/styles/index.css";
import { choiceGroup } from "@/components/choice-group";
import { controlRow } from "@/components/control-row";
import { infoHint } from "@/components/info-panel";
import { startPage } from "@/components/page";
import { flag } from "@/components/player-ui";
import { type RankedItem, rankedLists } from "@/components/ranked-lists";
import { loadLeaderboard } from "@/data/load";
import type { Gender } from "@/data/types";
import { readChoice, saveChoice } from "@/lib/address";
import { el } from "@/lib/dom";
import { countOf, formatWhole } from "@/lib/format";
import { countryUrl } from "@/lib/links";
import { MIN_FOR_AVERAGE } from "@/stats/country-numbers";
import { allPlayers, DEFAULT_MIN_MATCHES, INACTIVE_DAYS } from "@/stats/players";
import { type CountryRow, countryRows, SORT_KEYS, SORTS, sortCountries } from "./country-list";
import "./countries.css";

startPage({
  id: "countries",
  className: "countries-page",
  loading: "Loading countries…",
  load: loadLeaderboard,
  show: (app, data, bar) => {
    let sort = readChoice("sort", SORT_KEYS, "topAverage");
    const entries = allPlayers(data);
    const countries = { men: countryRows(entries, "men"), women: countryRows(entries, "women") };
    const item = (row: CountryRow, gender: Gender): RankedItem => ({
      picture: flag(row),
      name: row.name,
      href: countryUrl(row.org, { womenFirst: gender === "women", inactive: false, fewMatches: false }),
      // The number on the right is not said twice.
      line:
        sort === "topAverage"
          ? `Average player ${formatWhole(row.average)}`
          : `Top 5 average ${formatWhole(row.topAverage)}`,
      note: `${countOf(row.players, "player", "players")}, best: ${row.best}`,
      range: row,
      value: formatWhole(row[sort]),
    });
    const lists = rankedLists(bar, (gender) => ({
      count: countOf(countries[gender].rows.length, "country", "countries"),
      order: SORTS[sort].order,
      items: sortCountries(countries[gender].rows, sort).map((row) => item(row, gender)),
    }));
    const sorts = choiceGroup(
      "Sort countries",
      SORT_KEYS.map((value) => ({ value, label: SORTS[value].label })),
      sort,
      (key) => {
        sort = key;
        saveChoice("sort", key, "topAverage");
        lists.redraw();
      },
    );
    app.replaceChildren(
      el("section", { className: "table-hero" }, [
        el("h1", { text: "Countries by strength" }),
        el("p", {
          className: "lead",
          text: "The average rating of the five best players of each country. Open one to see its players.",
        }),
        el("div", { className: "controls" }, [controlRow("Sort", sorts.element)]),
      ]),
      lists.element,
      infoHint(
        `Each line runs from the lowest to the highest rated player, with a mark at the average player. Players with ${DEFAULT_MIN_MATCHES} or more matches and one in the last ${INACTIVE_DAYS} days count. Left out are ${countries.men.small} countries with fewer than ${MIN_FOR_AVERAGE} such men, and ${countries.women.small} with fewer than ${MIN_FOR_AVERAGE} such women.`,
      ),
    );
  },
});
