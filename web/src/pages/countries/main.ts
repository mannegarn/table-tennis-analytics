// Entry of the "Countries" page (countries.html): the countries by the level of their players,
// men and women apart. A country opens its players on the Ratings page. The sums: country-list.ts.

import "@/styles/index.css";
import { choiceGroup } from "@/components/choice-group";
import { controlRow } from "@/components/control-row";
import { genderSwitch } from "@/components/gender-columns";
import { listTabs, type PageList } from "@/components/list-tabs";
import { startPage } from "@/components/page";
import { flag } from "@/components/player-ui";
import { type RankedItem, rankedList } from "@/components/ranked-lists";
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
  className: "countries-page",
  loading: "Loading countries…",
  load: loadLeaderboard,
  show: (app, data) => {
    let sort = readChoice("sort", SORT_KEYS, "topAverage");
    const entries = allPlayers(data);
    const countries = { men: countryRows(entries, "men"), women: countryRows(entries, "women") };
    const item = (row: CountryRow, gender: Gender): RankedItem => ({
      picture: () => flag(row),
      name: row.name,
      href: countryUrl(row.org, { first: gender, inactive: false, fewMatches: false }),
      // The number on the right is not said twice.
      line:
        sort === "topAverage"
          ? `Player average ${formatWhole(row.average)}`
          : `Top 5 average ${formatWhole(row.topAverage)}`,
      note: `${countOf(row.players, "player", "players")}, best: ${row.best}`,
      range: row,
      value: formatWhole(row[sort]),
    });
    const list = (): PageList =>
      rankedList({
        id: "countries",
        explained: "ratings",
        tab: "Countries",
        of: ["country", "countries"],
        order: SORTS[sort].order,
        hints: [
          `Players count if they have ${DEFAULT_MIN_MATCHES} or more matches, and one in the last ${INACTIVE_DAYS} days. A country needs ${MIN_FOR_AVERAGE} such players to be on a list. That leaves out ${countries.men.small} countries for the men, and ${countries.women.small} for the women.`,
        ],
        pick: (gender) => sortCountries(countries[gender].rows, sort).map((row) => item(row, gender)),
      });
    const lists = listTabs(genderSwitch(), [list()]);
    const sorts = choiceGroup(
      "Sort countries",
      SORT_KEYS.map((value) => ({ value, label: SORTS[value].label })),
      sort,
      (key) => {
        sort = key;
        saveChoice("sort", key, "topAverage");
        lists.redraw([list()]);
      },
    );
    app.replaceChildren(
      el("section", { className: "page-head" }, [
        el("h1", { text: "Countries by strength" }),
        el("p", {
          className: "lead",
          text: "The average rating of the five best players of each country. The bars run from the lowest to the highest rated player, with a mark at the average of all players.",
        }),
        el("div", { className: "controls" }, [controlRow("Sort", sorts.element)]),
      ]),
      lists.element,
    );
  },
});
