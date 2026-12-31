// The best players of one tournament series, such as WTT Champions: titles, wins, win rate and events
// played. They are tabs beside the list of its events. All of it comes from series/<name>.json
// (app/lib/series.py).

import { factLines } from "@/components/fact-rows";
import type { Lines, PageList } from "@/components/list-tabs";
import { fullRecord, personIn, RECORD_WORDS, recordLine, titleLine } from "@/components/player-lines";
import type { SeriesData, SeriesPlayer } from "@/data/types";
import { countOf, formatWhole } from "@/lib/format";
import { seriesMatchesUrl } from "@/lib/links";
import { bestRates, mostEvents, mostWins } from "@/stats/player-lists";

/** What the series is made of: "event", "events" or "season", "seasons". */
type Unit = readonly [one: string, more: string];

/** Only the lists that say something: a league has no titles, and a single event no regulars. */
export function seriesLists(data: SeriesData, [one, more]: Unit): PageList[] {
  const { name, min_matches: minimum } = data;
  const person = personIn(data.players);
  const everyone = [...data.men.players, ...data.women.players];
  const entered = new Map(everyone.map(({ player, events }) => [player, events]));
  const titlesOf = new Map([...data.men.titles, ...data.women.titles].map(({ player, won }) => [player, won.length]));
  const matchesOf = (player: string): string => seriesMatchesUrl(player, name);
  const shared = {
    of: ["player", "players"],
    plainIntro: true,
    empty: (gender) => `None for the ${gender}.`,
    playersOf: ({ player }) => player,
  } satisfies Partial<Lines<{ player: string }>>;
  const opens = "Open a line to see the matches.";

  const titles = factLines({
    ...shared,
    id: "titles",
    tab: "Titles",
    intro: `The most ${name} titles.`,
    order: "most titles first",
    hints: ["Every won singles final counts as one title. Open a line to see them."],
    pick: (gender) => data[gender].titles,
    row: titleLine(
      person,
      ({ player, finals }) =>
        `${countOf(finals, "final", "finals")} in ${countOf(entered.get(player) ?? 0, one, more)}`,
    ),
  });
  const wins = factLines({
    ...shared,
    id: "wins",
    tab: "Wins",
    intro: `The most won matches: ${name}.`,
    order: "most wins first",
    hints: [`Everyone with a win. ${opens}`],
    pick: (gender) => mostWins(data[gender].players.filter((player) => player.wins > 0)),
    row: recordLine<SeriesPlayer>(person, RECORD_WORDS.wins, matchesOf),
  });
  const rate = factLines({
    ...shared,
    id: "win-rate",
    tab: "Win rate",
    intro: `The highest win rates: ${name}.`,
    order: "highest win rate first",
    hints: [`Players with ${formatWhole(minimum)} or more matches here. ${opens}`],
    pick: (gender) => bestRates(data[gender].players.filter(({ matches }) => matches >= minimum)),
    row: recordLine<SeriesPlayer>(person, RECORD_WORDS.rate, matchesOf),
  });
  const appearances = factLines({
    ...shared,
    id: "appearances",
    tab: "Appearances",
    intro: `The most ${more} played: ${name}.`,
    order: `most ${more} first`,
    hints: [`A player needs a rated match for the ${one} to count. However many they had, it counts once. ${opens}`],
    pick: (gender) => mostEvents(data[gender].players),
    row: recordLine<SeriesPlayer>(
      person,
      (row) => {
        const won = titlesOf.get(row.player);
        return {
          value: formatWhole(row.events),
          valueNote: row.events === 1 ? one : more,
          notes: [...(won ? [countOf(won, "title", "titles")] : []), fullRecord(row)],
        };
      },
      matchesOf,
    ),
  });

  return [
    ...(data.men.titles.length + data.women.titles.length > 0 ? [titles] : []),
    wins,
    ...(everyone.some(({ matches }) => matches >= minimum) ? [rate] : []),
    ...(everyone.some(({ events }) => events > 1) ? [appearances] : []),
  ];
}
