// How many matches there are, from when to when, and how much is known about each.

import { infoPair, infoPanel } from "@/components/info-panel";
import { plainTable } from "@/components/plain-table";
import type { AboutData } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDate, formatPercent, formatWhole } from "@/lib/format";

type Counted = "matches" | "set_scores" | "every_point";

/** A number, with what share of the matches it is below it. */
const withShare = (n: number, matches: number): HTMLElement =>
  el("span", {}, [
    document.createTextNode(formatWhole(n)),
    el("small", { text: formatPercent(matches ? (100 * n) / matches : 0) }),
  ]);

export function totals({ years, rated_players: players }: AboutData): HTMLElement {
  const { men, women } = years;
  const sum = (rows: typeof men, what: Counted): number => rows.reduce((total, row) => total + row[what], 0);
  const both = [...men, ...women];
  const sides = [men, women, both];
  const share = (what: Counted): HTMLElement[] => sides.map((rows) => withShare(sum(rows, what), sum(rows, "matches")));
  const day = (date: string | undefined): string => (date ? formatDate(date) : "None");
  const dates = (rows: typeof men, which: "first" | "last"): string[] => rows.map((row) => row[which]).sort();

  const inTotal = plainTable(
    ["", "Men", "Women", "Total"],
    [
      ["First match", ...sides.map((rows) => day(dates(rows, "first")[0]))],
      ["Latest match", ...sides.map((rows) => day(dates(rows, "last").at(-1)))],
      ["Players", ...[players.men, players.women, players.men + players.women].map(formatWhole)],
      ["Matches", ...sides.map((rows) => formatWhole(sum(rows, "matches")))],
      ["With set scores", ...share("set_scores")],
      ["Point by point", ...share("every_point")],
    ],
    { numbers: true },
  );
  const newestFirst = [...new Set(both.map(({ year }) => year))].sort((a, b) => b - a);
  const byYear = plainTable(
    ["Year", "Men", "Women", "Point by point"],
    newestFirst.map((year) => {
      const of = (rows: typeof men) => rows.filter((row) => row.year === year);
      return [
        String(year),
        formatWhole(sum(of(men), "matches")),
        formatWhole(sum(of(women), "matches")),
        withShare(sum(of(both), "every_point"), sum(of(both), "matches")),
      ];
    }),
    { numbers: true },
  );
  return el("section", { className: "totals" }, [
    infoPair([infoPanel("In total", [inTotal]), infoPanel("Matches by year", [byYear])]),
    el("p", {
      className: "info-hint",
      text: "Point by point: every point is on record, with who served. That is so for most WTT matches since 2025, and for many in the German Bundesliga of the men and the Japanese T.League.",
    }),
  ]);
}
