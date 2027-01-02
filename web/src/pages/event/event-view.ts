// The page of one event: header, and a tab each for the podium of the singles (singles-view.ts) or who
// won the most matches, the biggest upsets, whose rating rose and fell, and every match (match-lists.ts).
//
// All of it comes from events/<event_sk>.json (app/lib/events.py).

import { beat, factLines, factRow } from "@/components/fact-rows";
import { heroTile } from "@/components/info-panel";
import { listTabs, type PageList } from "@/components/list-tabs";
import { oddsText } from "@/components/match-odds";
import { countryFlag } from "@/components/player-ui";
import type { EventData } from "@/data/types";
import { el } from "@/lib/dom";
import {
  capitalise,
  countOf,
  formatChance,
  formatDate,
  formatDates,
  formatPercent,
  formatPlace,
  formatWhole,
} from "@/lib/format";
import { eventsUrl, h2hUrl, playerUrl } from "@/lib/links";
import { leagueOf } from "@/stats/leagues";
import { GENDER_OWN, GENDERS } from "@/stats/players";
import { biggestUpsets, hasTeamAndSingles, MIN_WINS, matchesOf, mostWon, roundNote, tallies } from "./event-matches";
import { matchList } from "./match-lists";
import { ratingChanges } from "./rating-changes";
import { type Side, type SideOf, sideFinder, sideSwitch } from "./sides";
import { singlesList } from "./singles-view";

const allEvents = (): HTMLElement =>
  el("p", { className: "event-all" }, [
    el("a", { text: "All events and league seasons", attrs: { href: eventsUrl() } }),
  ]);

function hero(event: EventData, sides: Side[]): HTMLElement {
  const league = leagueOf(event.league);
  // Most names already say the competition, such as "WTT Feeder Gdansk 2026".
  const competition = event.name.includes(event.competition) ? null : event.competition;
  // Some league seasons have no place at all.
  const place = formatPlace(event.city, event.country) || league.name;
  const flag = event.iso ?? league.flag;
  return el("section", { className: "page-head" }, [
    el("h1", { text: event.name }),
    el("p", { className: "lead event-lead" }, [
      competition ? el("span", { text: competition }) : null,
      el("span", { text: formatDates(event.start, event.end) + (event.in_progress ? " · In progress" : "") }),
      el("span", { className: "event-place" }, [flag ? countryFlag(flag, 24) : null, el("span", { text: place })]),
    ]),
    el(
      "div",
      { className: "controls hero-tiles" },
      sides.map(({ gender, matches, players }) =>
        heroTile({
          label: `${capitalise(GENDER_OWN[gender])} matches`,
          value: formatWhole(matches.length),
          note: countOf(players.length, "player", "players"),
        }),
      ),
    ),
  ]);
}

const wins = (sideOf: SideOf): PageList =>
  factLines({
    id: "wins",
    tab: "Wins",
    intro: "Who won the most matches at this event.",
    plainIntro: true,
    of: ["player", "players"],
    order: "most wins first",
    hints: [`Players with ${MIN_WINS} or more wins here.`],
    pick: (gender) => mostWon(sideOf(gender).players),
    playersOf: ({ player }) => player.player_sk,
    row: ({ player, won, lost, played }, gender, place) =>
      factRow(
        {
          player,
          gender,
          place,
          // Only the number: the tab says what it is, and a long name needs the room on a phone.
          value: formatWhole(won),
          // Draws are left out of the win %, as on every page.
          notes: [`${countOf(played, "match", "matches")}, ${formatPercent((100 * won) / (won + lost))} won`],
        },
        playerUrl(player.player_sk),
      ),
    empty: "None at this event.",
  });

function upsets(event: EventData, sides: Side[], sideOf: SideOf): PageList {
  const showTeam = hasTeamAndSingles(sides.flatMap(({ matches }) => matches));
  return factLines({
    id: "upsets",
    explained: "win-chance",
    tab: "Upsets",
    intro: "Matches won by the player with the lower chance.",
    of: ["upset", "upsets"],
    order: "biggest upset first",
    hints: [
      `The percentage is the winner's win chance before the match. Only matches where both players had a ± of ${event.max_rd} or less count. Open a match to compare the two players.`,
    ],
    pick: (gender) => biggestUpsets(sideOf(gender).matches),
    playersOf: ({ winner }) => winner.player_sk,
    row: (match, gender, place) => {
      const { winner, loser, score, chance, date, before } = match;
      return factRow(
        {
          player: winner,
          gender,
          place,
          value: formatChance(chance),
          line: beat(loser.name, score),
          notes: [oddsText({ before }), [formatDate(date), roundNote(match, showTeam)].filter(Boolean).join(", ")],
        },
        h2hUrl(winner.player_sk, loser.player_sk),
      );
    },
    empty: "None at this event.",
  });
}

export function eventPage(event: EventData): HTMLElement[] {
  const sides = GENDERS.map((gender): Side => {
    const matches = matchesOf(event, gender);
    return { gender, matches, players: tallies(matches) };
  }).filter(({ matches }) => matches.length > 0);
  const columns = sideSwitch(sides);
  if (sides.length === 0) return [hero(event, sides), allEvents()];
  const genders = sides.map(({ gender }) => gender);
  const sideOf = sideFinder(sides);
  const matches = matchList(sideOf, genders, () => lists.redraw(pageLists()));
  // Team events and league seasons have no single winner in the data.
  const hasTitle = genders.some((gender) => event.titles[gender]);
  const pageLists = (): PageList[] =>
    [
      singlesList(event, genders, sideOf),
      hasTitle ? null : wins(sideOf),
      upsets(event, sides, sideOf),
      ...ratingChanges(sideOf, event.max_rd),
      matches(),
    ].filter((list) => list !== null);
  const head = hero(event, sides);
  const lists = listTabs(columns, pageLists(), { genders, head });
  return [head, lists.element, allEvents()];
}

export function unknownEvent(): HTMLElement[] {
  return [
    el("section", { className: "page-head" }, [
      el("h1", { text: "Event not found" }),
      el("p", { className: "lead", text: "There is no event with this address." }),
    ]),
    allEvents(),
  ];
}
