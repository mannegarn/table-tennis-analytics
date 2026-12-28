// The page of one event: header, the podium of the singles (singles-view.ts) or who won the most
// matches, then the biggest upsets, the rating gained and lost, and every match (match-table.ts).
//
// All of it comes from events/<event_sk>.json (app/lib/events.py).

import { beat, factList, factRow } from "@/components/fact-rows";
import { heroTile, infoHint, infoPanel } from "@/components/info-panel";
import { countryFlag } from "@/components/player-ui";
import type { EventData, Gender } from "@/data/types";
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
import { biggestUpsets, hasTeamAndSingles, matchesOf, mostWon, roundNote, tallies } from "./event-matches";
import { matchTable } from "./match-table";
import { ratingChanges } from "./rating-changes";
import { type Side, type SidePair, sidePair, sideSwitch } from "./sides";
import { singlesPanel } from "./singles-view";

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
  return el("section", { className: "table-hero" }, [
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

/** A panel with a list for the men and one for the women. Nothing if both are empty. */
function listPanel<T>(
  { title, id, hint }: { title: string; id: string; hint?: string },
  sides: Side[],
  pair: SidePair,
  pick: (side: Side) => T[],
  row: (item: T, gender: Gender) => HTMLElement,
): HTMLElement | null {
  if (sides.every((side) => pick(side).length === 0)) return null;
  return infoPanel(
    title,
    [
      pair((side) => factList(pick(side), (item) => row(item, side.gender), "None at this event.")),
      hint ? infoHint(hint) : null,
    ],
    { id },
  );
}

function wins(sides: Side[], pair: SidePair): HTMLElement | null {
  return listPanel(
    { title: "Most matches won", id: "wins" },
    sides,
    pair,
    ({ players }) => mostWon(players),
    ({ player, won, lost, played }, gender) =>
      factRow(
        {
          player,
          gender,
          // Only the number: the title says what it is, and a long name needs the room on a phone.
          value: formatWhole(won),
          // Draws are left out of the win %, as on every page.
          notes: [`${countOf(played, "match", "matches")}, ${formatPercent((100 * won) / (won + lost))} won`],
        },
        playerUrl(player.player_sk),
      ),
  );
}

function upsets(event: EventData, sides: Side[], pair: SidePair): HTMLElement | null {
  const showTeam = hasTeamAndSingles(sides.flatMap(({ matches }) => matches));
  return listPanel(
    {
      title: "Biggest upsets",
      id: "upsets",
      hint: `The percentage is the win chance the winner had before the match. Only matches where both ratings were sure (± of ${event.max_rd} or less) count. Open a match to compare the two players.`,
    },
    sides,
    pair,
    ({ matches }) => biggestUpsets(matches),
    (match, gender) => {
      const { winner, loser, score, chance, date } = match;
      return factRow(
        {
          player: winner,
          gender,
          value: formatChance(chance),
          line: beat(loser.name, score),
          notes: [[formatDate(date), roundNote(match, showTeam)].filter(Boolean).join(", ")],
        },
        h2hUrl(winner.player_sk, loser.player_sk),
      );
    },
  );
}

/** bar is the row in the top bar, for Both / Men / Women. */
export function eventPage(event: EventData, bar: HTMLElement): HTMLElement[] {
  const sides = GENDERS.map((gender): Side => {
    const matches = matchesOf(event, gender);
    return { gender, matches, players: tallies(matches) };
  }).filter(({ matches }) => matches.length > 0);
  const columns = sideSwitch(bar, sides);
  const pair = sidePair(sides, columns);
  const hasTitle = sides.some(({ gender }) => event.titles[gender]);
  return [
    hero(event, sides),
    singlesPanel(event, sides, pair),
    // Team events and league seasons have no single winner in the data.
    hasTitle ? null : wins(sides, pair),
    upsets(event, sides, pair),
    ratingChanges(sides, pair, event.max_rd),
    matchTable(sides, columns),
    allEvents(),
  ].filter((part) => part !== null);
}

export function unknownEvent(): HTMLElement[] {
  return [
    el("section", { className: "table-hero" }, [
      el("h1", { text: "Event not found" }),
      el("p", { className: "lead", text: "There is no event with this address." }),
    ]),
    allEvents(),
  ];
}
