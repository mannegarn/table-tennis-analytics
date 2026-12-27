// The page of one event: header, singles winners and final rounds, or who won the most
// matches, then the biggest upsets, the rating gained and every match (match-table.ts).
//
// All of it comes from events/<event_sk>.json (app/lib/events.py).

import { beat, factRow, genderLists } from "@/components/fact-rows";
import { heroTile, infoHint, infoPair, infoPanel } from "@/components/info-panel";
import { countryFlag, nameWithFlag } from "@/components/player-ui";
import type { EventData, Gender } from "@/data/types";
import { el } from "@/lib/dom";
import {
  capitalise,
  countOf,
  formatChance,
  formatDate,
  formatDates,
  formatPercent,
  formatScore,
  formatWhole,
} from "@/lib/format";
import { eventsUrl, h2hUrl, playerUrl } from "@/lib/links";
import { leagueOf } from "@/stats/leagues";
import { GENDER_LABEL, GENDER_OWN, GENDERS } from "@/stats/players";
import { roundName } from "@/stats/rounds";
import {
  biggestUpsets,
  type EventMatch,
  finalRounds,
  MIN_GAIN_MATCHES,
  matchesOf,
  mostGained,
  mostWon,
  type PlayerTally,
  type Round,
  tallies,
} from "./event-matches";
import { matchTable } from "./match-table";

/** What the page shows of the men or the women. */
interface Side {
  gender: Gender;
  matches: EventMatch[];
  players: PlayerTally[];
}

const allEvents = (): HTMLElement =>
  el("p", { className: "event-all" }, [
    el("a", { text: "All events and league seasons", attrs: { href: eventsUrl() } }),
  ]);

function hero(event: EventData, sides: Side[]): HTMLElement {
  const league = leagueOf(event.league);
  // Most names already say the competition, such as "WTT Feeder Gdansk 2026".
  const competition = event.name.includes(event.competition) ? null : event.competition;
  // Not "Singapore, Singapore". Some league seasons have no place at all.
  const place = [...new Set([event.city, event.country])].filter(Boolean).join(", ") || league.name;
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
  { title, id, hint, className }: { title: string; id: string; hint?: string; className?: string },
  sides: Side[],
  pick: (side: Side) => T[],
  row: (item: T, gender: Gender) => HTMLElement,
): HTMLElement | null {
  const lists = new Map(sides.map((side) => [side.gender, pick(side)]));
  if ([...lists.values()].every((list) => list.length === 0)) return null;
  return infoPanel(
    title,
    [
      genderLists((gender) => lists.get(gender) ?? [], row, "None at this event.", [...lists.keys()]),
      hint ? infoHint(hint) : null,
    ],
    { id, className },
  );
}

function winners(event: EventData, sides: Side[]): HTMLElement | null {
  const { players, titles } = event;
  const won = sides.filter(({ gender }) => titles[gender]);
  return listPanel(
    { title: won.length > 1 ? "Singles winners" : "Singles winner", id: "winners" },
    won,
    ({ gender }) => [titles[gender]].filter((title) => title !== null),
    (title, gender) => {
      const [winner, loser] = [players[title.winner], players[title.loser]];
      if (!winner || !loser) return el("span");
      const line = title.score
        ? capitalise(beat(loser.name, title.score))
        : `${loser.name} could not play or finish the final`;
      return factRow({ player: winner, gender, line, notes: [] }, playerUrl(winner.player_sk));
    },
  );
}

/** Winner, sets and loser. It opens the two players side by side. */
function roundRow({ winner, loser, score }: EventMatch): HTMLElement {
  const name = (player: EventMatch["winner"]): HTMLElement => nameWithFlag(player.name, player);
  return el("a", { className: "round-match", attrs: { href: h2hUrl(winner.player_sk, loser.player_sk) } }, [
    name(winner),
    el("strong", { className: "num", text: formatScore(score) }),
    name(loser),
  ]);
}

function rounds(sides: Side[]): HTMLElement | null {
  const found = sides
    .map(({ gender, matches }) => ({ gender, list: finalRounds(matches) }))
    .filter(({ list }) => list.length > 0);
  if (found.length === 0) return null;
  const roundList = ({ name, matches }: Round): HTMLElement[] => [
    el("h4", { text: name }),
    el(
      "ol",
      { className: "link-list" },
      matches.map((match) => el("li", {}, [roundRow(match)])),
    ),
  ];
  return infoPanel(
    "Final rounds",
    [
      infoPair(
        found.map(({ gender, list }) =>
          el("div", {}, [el("h3", { text: GENDER_LABEL[gender] }), ...list.flatMap(roundList)]),
        ),
      ),
    ],
    { id: "rounds" },
  );
}

function wins(sides: Side[]): HTMLElement | null {
  return listPanel(
    { title: "Most matches won", id: "wins" },
    sides,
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

function upsets(event: EventData, sides: Side[]): HTMLElement | null {
  return listPanel(
    {
      title: "Biggest upsets",
      id: "upsets",
      hint: `The percentage is the winner's chance before the match. Both ratings had a ± of ${event.max_rd} or less. Open one to compare the two.`,
    },
    sides,
    ({ matches }) => biggestUpsets(matches),
    ({ winner, loser, score, chance, date, round }, gender) =>
      factRow(
        {
          player: winner,
          gender,
          value: formatChance(chance),
          line: beat(loser.name, score),
          notes: [[formatDate(date), roundName(round)].filter(Boolean).join(", ")],
        },
        h2hUrl(winner.player_sk, loser.player_sk),
      ),
  );
}

function gains(event: EventData, sides: Side[]): HTMLElement | null {
  return listPanel(
    {
      title: "Most rating gained",
      id: "gains",
      hint: `All rating changes at this event together. Players with ${MIN_GAIN_MATCHES} or more matches here, and a rating with a ± of ${event.max_rd} or less before the first.`,
    },
    sides,
    ({ players }) => mostGained(players),
    ({ player, won, played, gained }, gender) =>
      factRow(
        {
          player,
          gender,
          value: `+${formatWhole(gained)}`,
          notes: [`${countOf(played, "match", "matches")}, ${formatWhole(won)} won`],
        },
        playerUrl(player.player_sk),
        "is-rise",
      ),
  );
}

export function eventPage(event: EventData): HTMLElement[] {
  const sides = GENDERS.map((gender): Side => {
    const matches = matchesOf(event, gender);
    return { gender, matches, players: tallies(matches) };
  }).filter(({ matches }) => matches.length > 0);
  const won = winners(event, sides);
  return [
    hero(event, sides),
    won,
    rounds(sides),
    // Team events and league seasons have no single winner in the data.
    won ? null : wins(sides),
    upsets(event, sides),
    gains(event, sides),
    matchTable(sides),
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
