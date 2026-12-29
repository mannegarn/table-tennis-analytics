// "How accurate the ratings are" on the About page: how often favourites really won.

import { columnHeading } from "@/components/scroll-table";
import type { Accuracy } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDecimal, formatWhole } from "@/lib/format";
import { point, section } from "./parts";

/** Always one decimal, so the numbers in a column line up. */
const percent = (n: number): string => `${formatDecimal(n)}%`;

/** One row per band: a bar for how often favourites won, a line for what was expected. */
function accuracyChart(accuracy: Accuracy): HTMLElement {
  const rows = accuracy.bands.map((band) =>
    el("tr", {}, [
      el("th", { attrs: { scope: "row" } }, [
        el("span", { text: `${band.from} to ${band.to}%` }),
        el("small", { text: `${formatWhole(band.matches)} matches` }),
      ]),
      el("td", { className: "acc-plot", attrs: { "aria-hidden": "true" } }, [
        el("div", { className: "acc-track", attrs: { style: `--won: ${band.won}%; --expected: ${band.expected}%` } }, [
          el("i"),
          el("b"),
        ]),
      ]),
      el("td", { className: "num", text: percent(band.expected) }),
      el("td", { className: "num acc-won", text: percent(band.won) }),
    ]),
  );
  /** A heading with the colour it has in the chart. */
  const head = (text: string, key: string): HTMLElement =>
    el("th", { attrs: { scope: "col" } }, [el("i", { className: `acc-key ${key}` }), document.createTextNode(text)]);
  return el("div", { className: "accuracy panel" }, [
    el("table", {}, [
      el("thead", {}, [
        el("tr", {}, [
          columnHeading("Favourite's chance"),
          el("td", { className: "acc-plot", attrs: { "aria-hidden": "true" } }),
          head("Expected", "is-line"),
          head("Won", "is-bar"),
        ]),
      ]),
      el("tbody", {}, rows),
    ]),
  ]);
}

export function accuracySection(accuracy: Accuracy): HTMLElement {
  const strong = accuracy.bands.find((band) => band.from === 80);
  return section("accuracy", "How accurate the ratings are", [
    el("div", { className: "ratings-grid" }, [
      el("div", {}, [
        el("ul", { className: "points" }, [
          point(
            "Expected and actual wins",
            `Before every match, the ratings give each player a win chance, based only on earlier matches. Over ${formatWhole(accuracy.matches)} matches, the favourite was expected to win ${percent(accuracy.expected)} of the time, and won ${percent(accuracy.won)}.`,
          ),
          point(
            "How to read the chart",
            "Matches are grouped by the favourite's chance. The bar shows how often favourites won, and the line shows what was expected. The closer they are, the better the ratings.",
          ),
          strong
            ? point(
                "Upsets",
                `Favourites with a win chance of 80 to 90% still lost ${percent(100 - strong.won)} of their matches. The ratings only use results, so they do not know about injuries or how two playing styles match up.`,
              )
            : null,
        ]),
        el("p", {
          className: "fine",
          text: `Not counted: ${formatWhole(accuracy.left_out)} matches that ended in a draw, or where both players had the same win chance.`,
        }),
      ]),
      accuracyChart(accuracy),
    ]),
  ]);
}
