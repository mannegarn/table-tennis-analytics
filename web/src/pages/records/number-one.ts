// Who was number one, month by month: a coloured bar for the men and one for the women, with
// the players and their months below it.

import { factRow } from "@/components/fact-rows";
import { type Filtering, ownList, type PageList, ripple, shownOf } from "@/components/list-tabs";
import { nobodyFits } from "@/components/player-filter";
import type { Gender, NumberOne, RecordsData } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatLongDate, formatMonth, formatMonths } from "@/lib/format";
import { playerUrl } from "@/lib/links";

/** Months since year 0, so two dates can be compared by month. */
const monthNumber = (iso: string): number => Number(iso.slice(0, 4)) * 12 + Number(iso.slice(5, 7)) - 1;

export interface Holder {
  player: NumberOne["player"];
  months: number;
  spells: NumberOne[];
}

/** One entry per player, most months first. */
export function holders(spells: NumberOne[]): Holder[] {
  const byPlayer = new Map<string, Holder>();
  for (const spell of spells) {
    const holder = byPlayer.get(spell.player.player_sk) ?? { player: spell.player, months: 0, spells: [] };
    holder.months += spell.months;
    holder.spells.push(spell);
    byPlayer.set(spell.player.player_sk, holder);
  }
  return [...byPlayer.values()].sort((a, b) => b.months - a.months);
}

/** The start of each year in the bar, as a share of its width. */
export function yearMarks(from: string, to: string): { year: number; at: number }[] {
  const start = monthNumber(from);
  const length = monthNumber(to) - start + 1;
  const marks: { year: number; at: number }[] = [];
  for (let year = Math.ceil(start / 12); year * 12 < start + length; year++) {
    marks.push({ year, at: (year * 12 - start) / length });
  }
  return marks;
}

/** "Oct 2022 – Apr 2023", or "Since May 2025" for the one that goes on. */
export const spellText = ({ from, to }: NumberOne, today: string): string =>
  to === today ? `Since ${formatMonth(from)}` : formatMonths(from, to);

/** Colours 1 to 3 go to the players with the most months. The rest share the last one. */
const colour = (place: number): string => `is-player-${Math.min(place, 3) + 1}`;

/** i: the place, which is also the colour in the bar. */
const whoFit = (players: Holder[], fits: Filtering["fits"]): { holder: Holder; i: number }[] =>
  players.map((holder, i) => ({ holder, i })).filter(({ holder }) => fits?.([holder.player.player_sk]) ?? true);

function list(data: RecordsData, gender: Gender, { fits, clear }: Filtering): HTMLElement {
  const spells = data[gender].number_ones;
  const players = holders(spells);
  const place = new Map(players.map((holder, i) => [holder.player.player_sk, i]));
  const shown = whoFit(players, fits);
  const bar = el(
    "div",
    { className: "reign-bar" },
    spells.map((spell) => {
      const part = el("span", { className: colour(place.get(spell.player.player_sk) ?? 3) });
      part.style.flexGrow = String(spell.months);
      part.title = `${spell.player.name}: ${spellText(spell, data.to)}`;
      return part;
    }),
  );
  const years = el(
    "div",
    { className: "reign-years" },
    yearMarks(data.number_one_since, data.to).map(({ year, at }) => {
      const mark = el("span", { text: String(year) });
      mark.style.left = `${at * 100}%`;
      return mark;
    }),
  );
  return el("div", { className: "number-one" }, [
    // The list below says the same in words.
    el("div", { className: "reign", attrs: { "aria-hidden": "true" } }, [bar, years]),
    el(
      "ol",
      { className: "link-list" },
      shown.length === 0
        ? [nobodyFits(clear)]
        : shown.map(({ holder: { player, months, spells: own }, i }) =>
            el("li", { attrs: ripple(i) }, [
              factRow(
                {
                  player,
                  gender,
                  value: countOf(months, "month", "months"),
                  notes: own.map((spell) => spellText(spell, data.to)), // One line each, with a dot (records.css).
                },
                playerUrl(player.player_sk),
                colour(i),
              ),
            ]),
          ),
    ),
  ]);
}

export const numberOnes = (data: RecordsData): PageList =>
  ownList({
    id: "number-one",
    explained: "ratings",
    tab: "Number one",
    intro: "Who was first on the Ratings page, month by month.",
    plainIntro: true,
    hints: [
      `First place at the end of each month, from ${formatLongDate(data.number_one_since)}. Before that, too few matches had been played. This is not the official world ranking.`,
    ],
    content: (gender, filtering) => list(data, gender, filtering),
    people: (gender) => holders(data[gender].number_ones).map(({ player }) => [player.player_sk]),
    count(gender, { fits }) {
      const players = holders(data[gender].number_ones);
      return [shownOf(whoFit(players, fits).length, players.length, ["player", "players"]), "most months first"];
    },
  });
