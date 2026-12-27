// "China in numbers": men and women of one country side by side, above the lists. It counts
// the players on the lists, so it follows every filter. The sums: stats/country-numbers.ts.

import { infoHint, infoPanel } from "@/components/info-panel";
import type { Gender, Player } from "@/data/types";
import { el } from "@/lib/dom";
import { formatMonth, formatPercent, formatWhole } from "@/lib/format";
import { type CountryNumbers, countryNumbers, MIN_FOR_AVERAGE } from "@/stats/country-numbers";
import { GENDER_LABEL, GENDERS } from "@/stats/players";
import type { PastMonth } from "@/stats/snapshot";

/** What is in one cell: the number, and small text under it. Null shows a dash. */
type Cell = { value: string; note?: string } | null;

/** As high as a number with a note, and nothing in it. */
const EMPTY: Cell = { value: "\u00a0", note: "\u00a0" };

const rating = (value: number | null): Cell => (value === null ? null : { value: formatWhole(value) });

/** \u00a0 keeps a number and its letter together: a narrow phone may split "2,648 W / 1,451 L".
    few: also shown when no list has enough players for an average.
    today: not known for a past month. */
const ROWS: { label: string; few?: true; today?: true; cell: (numbers: CountryNumbers) => Cell }[] = [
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
    today: true,
    cell: ({ age }) =>
      age && {
        value: `${age.youngest} to ${age.oldest}`,
        note: `Median ${age.median}`,
      },
  },
];

function hint(all: CountryNumbers[], past: PastMonth | null): string {
  const few = all.some(({ players }) => players > 0 && players < MIN_FOR_AVERAGE);
  const ages = all.some(({ age, unknownAges }) => age && unknownAges > 0);
  return [
    `Everyone on the lists below, with all their rated matches${past ? " up to then" : ""}.`,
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
function table(numbers: Record<Gender, CountryNumbers>, past: PastMonth | null): HTMLElement {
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
        // Unseen, but with its room, so the lists below do not move when you go to a month.
        el("tr", { className: row.today && past ? "is-off" : "", attrs: { role: "row" } }, [
          el("th", { text: row.label, attrs: { scope: "row", role: "rowheader" } }),
          ...GENDERS.map((gender) => cell(row.today && past ? EMPTY : row.cell(numbers[gender]))),
        ]),
      ),
    ),
  ]);
}

export interface CountrySummary {
  element: HTMLElement;
  /** country: its name, or null when not exactly one is chosen. Then there is no summary. */
  update: (country: string | null, players: Record<Gender, Player[]>, past: PastMonth | null) => void;
}

export function createCountrySummary(): CountrySummary {
  const element = el("div");
  /** The longest text under the table so far, for one country. */
  let longest = { country: "", text: "" };
  return {
    element,
    update(country, players, past) {
      if (country === null || GENDERS.every((gender) => players[gender].length === 0)) {
        element.replaceChildren();
        return;
      }
      const numbers = { men: countryNumbers(players.men), women: countryNumbers(players.women) };
      const text = hint([numbers.men, numbers.women], past);
      if (longest.country !== country || text.length > longest.text.length) longest = { country, text };
      const note = infoHint("");
      note.append(el("span", { text }));
      // Room for the longest, so the lists stay in place from month to month (months.css).
      note.dataset.room = longest.text;
      const panel = infoPanel(`${country} in numbers`, [table(numbers, past), note], { className: "country-summary" });
      if (past)
        panel.querySelector("h2")?.append(el("span", { className: "month-tag", text: formatMonth(past.month) }));
      element.replaceChildren(panel);
    },
  };
}
