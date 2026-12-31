// Lines about one player that more than one page has: the titles they won, and their record in a
// period or a tournament series. For the lists of factLines() (fact-rows.ts).

import type { Gender, PlayerTitles, RecentPlayer } from "@/data/types";
import { el } from "@/lib/dom";
import { capitalise, countOf, formatDate, formatPercent, formatWhole } from "@/lib/format";
import { eventUrl, finalsUrl, h2hUrl } from "@/lib/links";
import { type Counts, winShare } from "@/stats/player-lists";
import { recordText } from "@/stats/players";
import { beat, factParts, factRow } from "./fact-rows";
import { matchOdds } from "./match-odds";
import { withMedal } from "./medal";
import { openLine } from "./open-line";
import { thinLink } from "./thin-link";
import "./player-lines.css";

/** Finds a player of the page by player_sk. */
type Person = (sk: string) => RecentPlayer;

/** For a file with the names and photos in a list of their own. It has everyone on a list, so "Unknown" is only for the types. */
export const personIn =
  (players: Record<string, RecentPlayer>): Person =>
  (sk) =>
    players[sk] ?? { player_sk: sk, name: "Unknown", flag_url: null, photo_url: null };

const finalsPlayed = ({ finals }: PlayerTitles): string => `${countOf(finals, "final", "finals")} played`;

/** How many titles a player won. The line opens to show the finals. note: what stands under the name. */
export const titleLine =
  (person: Person, note = finalsPlayed) =>
  (row: PlayerTitles, gender: Gender, place?: number): HTMLElement => {
    const { player, won } = row;
    const { name } = person(player);
    return openLine(
      factParts({
        player: person(player),
        gender,
        place,
        value: String(won.length),
        valueNote: won.length === 1 ? "title" : "titles",
        notes: [note(row)],
      }),
      () => [
        el(
          "ul",
          { className: "won-finals" },
          won.map(({ event, event_sk, date, loser, score, before, chance }) =>
            el("li", {}, [
              withMedal(el("span", {}, [thinLink(event, eventUrl(event_sk))]), "gold"),
              el("small", {}, [
                thinLink(
                  capitalise(beat(person(loser).name, score)),
                  h2hUrl(player, loser),
                  `Compare ${name} and ${person(loser).name}`,
                ),
                document.createTextNode(`, ${formatDate(date)}`),
              ]),
              matchOdds({ before, chance }),
            ]),
          ),
        ),
        el("p", { className: "title-link" }, [thinLink(`All finals of ${name}`, finalsUrl(player))]),
      ],
    );
  };

type Row = Counts & { player: string };
interface Words {
  value: string;
  valueNote: string;
  /** A line each. */
  notes: string[];
}

const winRate = (row: Counts): string => formatPercent(100 * winShare(row));
/** "40 W / 12 L, 76.9% won". */
export const fullRecord = (row: Counts): string => `${recordText(row)}, ${winRate(row)} won`;

/** The number on the right, and what stands under the name. */
export const RECORD_WORDS = {
  wins: (row) => ({
    value: formatWhole(row.wins),
    valueNote: row.wins === 1 ? "win" : "wins",
    notes: [fullRecord(row)],
  }),
  matches: (row) => ({
    value: formatWhole(row.matches),
    valueNote: row.matches === 1 ? "match" : "matches",
    notes: [fullRecord(row)],
  }),
  rate: (row) => ({ value: winRate(row), valueNote: "won", notes: [recordText(row)] }),
} satisfies Record<string, (row: Counts) => Words>;

/** One number of a player. The line opens url: the matches behind it, where the same numbers stand on top. */
export const recordLine =
  <T extends Row>(person: Person, words: (row: T) => Words, url: (player: string) => string) =>
  (row: T, gender: Gender, place?: number): HTMLElement => {
    return factRow({ player: person(row.player), gender, place, ...words(row) }, url(row.player));
  };
