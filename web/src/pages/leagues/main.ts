// Entry of the "Leagues" page (leagues.html): how strong each league and event is, men and
// women apart. The numbers come from leagues.json (app/lib/strength.py), names and flags
// from stats/leagues.ts, and the order from league-list.ts.

import "@/styles/index.css";
import { choiceGroup } from "@/components/choice-group";
import { controlRow } from "@/components/control-row";
import { genderSwitch } from "@/components/gender-columns";
import { infoHint } from "@/components/info-panel";
import { startPage } from "@/components/page";
import { leagueFlag } from "@/components/player-ui";
import { type RankedItem, rankedLists } from "@/components/ranked-lists";
import { loadLeagues } from "@/data/load";
import type { LeagueStrength } from "@/data/types";
import { readChoice, saveChoice } from "@/lib/address";
import { el } from "@/lib/dom";
import { countOf, formatDates, formatWhole } from "@/lib/format";
import { eventsUrl } from "@/lib/links";
import { leagueOf } from "@/stats/leagues";
import { matchesText, SORT_KEYS, SORTS, sortLeagues } from "./league-list";
import "./leagues.css";

startPage({
  className: "leagues-page",
  loading: "Loading leagues…",
  load: loadLeagues,
  show: (app, data, bar) => {
    let sort = readChoice("sort", SORT_KEYS, "match_average");
    const item = (row: LeagueStrength): RankedItem => {
      const league = leagueOf(row.league);
      return {
        picture: () => leagueFlag(league.flag, 32),
        name: row.competition,
        href: eventsUrl(league.name, row.competition),
        // The number on the right is not said twice.
        line:
          sort === "average"
            ? `Match strength ${formatWhole(row.match_average)}`
            : `Average player ${formatWhole(row.average)}`,
        note: `${matchesText(row)}, ${countOf(row.players, "player", "players")}`,
        range: row,
        value: formatWhole(row[sort]),
      };
    };
    const lists = rankedLists(genderSwitch(bar), (gender) => ({
      count: countOf(data[gender].length, "competition", "competitions"),
      order: SORTS[sort].order,
      items: sortLeagues(data[gender], sort).map(item),
    }));
    const sorts = choiceGroup(
      "Sort competitions",
      SORT_KEYS.map((value) => ({ value, label: SORTS[value].label })),
      sort,
      (key) => {
        sort = key;
        saveChoice("sort", key, "match_average");
        lists.redraw();
      },
    );
    /** Any line with matches that do not count, to explain what "184 of 185 matches" means. */
    const part = [...data.men, ...data.women].find((row) => row.matches < row.played);
    const example = part
      ? ` "${matchesText(part)}" means that ${formatWhole(part.matches)} of the ${formatWhole(part.played)} are counted.`
      : "";
    app.replaceChildren(
      el("section", { className: "table-hero" }, [
        el("h1", { text: "Leagues by strength" }),
        el("p", {
          className: "lead",
          text: `Leagues and events, ${formatDates(data.from, data.to)}. The higher the match strength, the better the players who meet there. The bars run from the lowest to the highest player, with a mark at the average.`,
        }),
        el("div", { className: "controls" }, [controlRow("Sort", sorts.element)]),
      ]),
      lists.element,
      infoHint(
        'Match strength is the average rating of the two players, over all matches, so someone who plays more counts more. "Average player" is the average rating of everyone who played, each counted once.',
      ),
      infoHint(
        `Only matches where both ratings were sure (± of ${data.max_rd} or less) are counted, and a competition needs ${data.min_matches} of those.${example} Ratings are from before each match. Men and women are rated separately, so do not compare their numbers.`,
      ),
    );
  },
});
