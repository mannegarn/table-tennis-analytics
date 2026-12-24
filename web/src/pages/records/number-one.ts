// Who was number one, month by month: a coloured bar for the men and one for the women, with
// the players and their months below it.

import { factRow } from "@/components/fact-rows";
import { infoHint, infoPair, infoPanel } from "@/components/info-panel";
import type { Gender, NumberOne, RecordsData } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatLongDate, formatMonth, formatMonths } from "@/lib/format";
import { playerUrl } from "@/lib/links";
import { GENDER_LABEL, GENDERS } from "@/stats/players";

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

/** "Oct 2022 – Apr 2023, since May 2025". */
export function spellText(spells: NumberOne[], today: string): string {
  return spells
    .map(({ from, to }) => (to === today ? `since ${formatMonth(from)}` : formatMonths(from, to)))
    .join(", ")
    .replace(/^since/, "Since");
}

/** Colours 1 to 3 go to the players with the most months. The rest share the last one. */
const colour = (place: number): string => `is-player-${Math.min(place, 3) + 1}`;

function list(data: RecordsData, gender: Gender): HTMLElement {
  const spells = data[gender].number_ones;
  const players = holders(spells);
  const place = new Map(players.map((holder, i) => [holder.player.player_sk, i]));
  const bar = el(
    "div",
    { className: "reign-bar" },
    spells.map((spell) => {
      const part = el("span", { className: colour(place.get(spell.player.player_sk) ?? 3) });
      part.style.flexGrow = String(spell.months);
      part.title = `${spell.player.name}, ${spellText([spell], data.to)}`;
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
  return el("div", {}, [
    el("h3", { text: GENDER_LABEL[gender] }),
    // The list below says the same in words.
    el("div", { attrs: { "aria-hidden": "true" } }, [bar, years]),
    el(
      "ol",
      { className: "link-list" },
      players.map(({ player, months, spells: own }, i) =>
        el("li", {}, [
          factRow(
            {
              player,
              gender,
              value: countOf(months, "month", "months"),
              notes: [spellText(own, data.to)],
            },
            playerUrl(player.player_sk),
            colour(i),
          ),
        ]),
      ),
    ),
  ]);
}

export function numberOnes(data: RecordsData): HTMLElement {
  return infoPanel(
    "Number one",
    [
      infoPair(GENDERS.map((gender) => list(data, gender))),
      infoHint(
        `First place on the Ratings page at the end of each month, from the matches up to that day. It starts on ${formatLongDate(data.number_one_since)}, when enough matches had been played. This is not the official world ranking.`,
      ),
    ],
    { id: "number-one" },
  );
}
