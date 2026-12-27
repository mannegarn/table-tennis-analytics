// "China in numbers": men and women of one country side by side, above the lists. It counts
// the players on the lists, so it follows every filter. The sums: country-numbers.ts.

import { infoHint, infoPanel } from "@/components/info-panel";
import type { Gender, Player } from "@/data/types";
import { el } from "@/lib/dom";
import { formatPercent, formatWhole } from "@/lib/format";
import { GENDER_LABEL, GENDERS } from "@/stats/players";
import { type CountryNumbers, countryNumbers, MIN_FOR_AVERAGE } from "./country-numbers";

/** What is in one cell: the number, and small text under it. Null shows a dash. */
type Cell = { value: string; note?: string } | null;

const rating = (value: number | null): Cell => (value === null ? null : { value: formatWhole(value) });

/** \u00a0 keeps a number and its letter together: a narrow phone may split "2,648 W / 1,451 L".
    few: also shown when no list has enough players for an average. */
const ROWS: { label: string; few?: true; cell: (numbers: CountryNumbers) => Cell }[] = [
  { label: "Players", few: true, cell: ({ players }) => ({ value: formatWhole(players) }) },
  {
    label: "Won",
    few: true,
    cell: ({ winPct, wins, losses }) =>
      winPct === null
        ? null
        : { value: formatPercent(winPct), note: `${formatWhole(wins)}\u00a0W / ${formatWhole(losses)}\u00a0L` },
  },
  { label: "Highest rating", few: true, cell: ({ highest }) => rating(highest) },
  { label: "Average rating", cell: ({ average }) => rating(average) },
  { label: "Top 5 average", cell: ({ topAverage }) => rating(topAverage) },
  { label: "Lowest rating", cell: ({ lowest }) => rating(lowest) },
  {
    label: "Age",
    cell: ({ age }) =>
      age && {
        value: `${age.youngest} to ${age.oldest}`,
        note: `Median ${age.median}`,
      },
  },
];

function hint(all: CountryNumbers[]): string {
  const few = all.some(({ players }) => players > 0 && players < MIN_FOR_AVERAGE);
  const ages = all.some(({ age, unknownAges }) => age && unknownAges > 0);
  return [
    "Everyone on the lists below, with all their rated matches.",
    few ? `Averages need ${MIN_FOR_AVERAGE} or more players.` : "",
    ages ? "Unknown ages are left out." : "",
  ]
    .filter(Boolean)
    .join(" ");
}

/**
 * The roles say what the tags already say. On a wide screen the table lies on its side
 * (ratings.css), and with that layout browsers forget that it is a table.
 */
function table(numbers: Record<Gender, CountryNumbers>): HTMLElement {
  const enough = GENDERS.some((gender) => numbers[gender].players >= MIN_FOR_AVERAGE);
  const cell = (content: Cell): HTMLElement =>
    el("td", { attrs: { role: "cell" } }, [
      el("b", { className: "num", text: content?.value ?? "–" }),
      content?.note ? el("small", { text: content.note }) : null,
    ]);
  return el("table", { className: "country-table", attrs: { role: "table" } }, [
    el("thead", { attrs: { role: "rowgroup" } }, [
      el("tr", { attrs: { role: "row" } }, [
        el("td", { attrs: { role: "cell" } }),
        ...GENDERS.map((gender) =>
          el("th", { text: GENDER_LABEL[gender], attrs: { scope: "col", role: "columnheader" } }),
        ),
      ]),
    ]),
    el(
      "tbody",
      { attrs: { role: "rowgroup" } },
      ROWS.filter(({ few }) => few || enough).map((row) =>
        el("tr", { attrs: { role: "row" } }, [
          el("th", { text: row.label, attrs: { scope: "row", role: "rowheader" } }),
          ...GENDERS.map((gender) => cell(row.cell(numbers[gender]))),
        ]),
      ),
    ),
  ]);
}

export interface CountrySummary {
  element: HTMLElement;
  /** country: its name, or null when not exactly one is chosen. Then there is no summary. */
  update: (country: string | null, players: Record<Gender, Player[]>) => void;
}

export function createCountrySummary(): CountrySummary {
  const element = el("div");
  return {
    element,
    update(country, players) {
      if (country === null || GENDERS.every((gender) => players[gender].length === 0)) {
        element.replaceChildren();
        return;
      }
      const numbers = { men: countryNumbers(players.men), women: countryNumbers(players.women) };
      element.replaceChildren(
        infoPanel(`${country} in numbers`, [table(numbers), infoHint(hint([numbers.men, numbers.women]))], {
          className: "country-summary",
        }),
      );
    },
  };
}
