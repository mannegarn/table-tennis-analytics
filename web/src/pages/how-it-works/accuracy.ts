// "How accurate the ratings are": how often favourites really won.

import { columnHeading } from "@/components/scroll-table";
import type { Accuracy } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDecimal, formatWhole } from "@/lib/format";
import { section, tile } from "./parts";

/** Always one decimal, so the numbers in a column line up. */
const percent = (n: number): string => `${formatDecimal(n)}%`;

/** One row per band: a bar for how often favourites won, a line for what was expected. */
function accuracyChart(accuracy: Accuracy): HTMLElement {
  const rows = accuracy.bands.map((band) =>
    el("tr", { attrs: { role: "row" } }, [
      el("th", { attrs: { scope: "row", role: "rowheader" } }, [
        el("span", { text: `${band.from} to ${band.to}%` }),
        el("small", { text: `${formatWhole(band.matches)} matches` }),
      ]),
      el("td", { className: "acc-plot", attrs: { "aria-hidden": "true" } }, [
        el("div", { className: "acc-track", attrs: { style: `--won: ${band.won}%; --expected: ${band.expected}%` } }, [
          el("i"),
          el("b"),
        ]),
      ]),
      el("td", { className: "num", text: percent(band.expected), attrs: { role: "cell" } }),
      el("td", { className: "num acc-won", text: percent(band.won), attrs: { role: "cell" } }),
    ]),
  );
  /** A heading with the colour it has in the chart. */
  const head = (text: string, key: string): HTMLElement =>
    el("th", { attrs: { scope: "col", role: "columnheader" } }, [
      el("i", { className: `acc-key ${key}` }),
      document.createTextNode(text),
    ]);
  const bandHead = columnHeading("Favourite's chance");
  bandHead.setAttribute("role", "columnheader");
  return el("div", { className: "accuracy panel" }, [
    // Narrow containers lay each row out as a grid (how-it-works.css), so explicit roles keep table semantics.
    el("table", { attrs: { role: "table" } }, [
      el("thead", { attrs: { role: "rowgroup" } }, [
        el("tr", { attrs: { role: "row" } }, [
          bandHead,
          el("td", { className: "acc-plot", attrs: { "aria-hidden": "true" } }),
          head("Expected", "is-line"),
          head("Won", "is-bar"),
        ]),
      ]),
      el("tbody", { attrs: { role: "rowgroup" } }, rows),
    ]),
  ]);
}

export function accuracySection(accuracy: Accuracy): HTMLElement {
  const strong = accuracy.bands.find((band) => band.from === 80);
  return section("accuracy", "How accurate the ratings are", [
    tile("div", {
      title: `Favourites won ${percent(accuracy.won)}`,
      line: `Expected: ${percent(accuracy.expected)}, over ${formatWhole(accuracy.matches)} matches.`,
      more: "How to read the chart",
      bullets: [
        "Every win chance uses only earlier matches.",
        "Matches are grouped by the favourite's chance. The bar is what favourites won, the line what was expected.",
        "The closer the two are, the more reliable the win chances.",
        ...(strong ? [`Favourites with a chance of 80 to 90% still lost ${percent(100 - strong.won)}.`] : []),
        "The match-rating does not know about injuries or playing styles.",
        `Not counted: ${formatWhole(accuracy.left_out)} draws and matches with equal win chances.`,
      ],
    }),
    accuracyChart(accuracy),
  ]);
}
