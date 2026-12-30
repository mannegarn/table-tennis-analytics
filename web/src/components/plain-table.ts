// A small table with a heading for each column and each row, for facts. For a long list that sorts and
// scrolls there is scroll-table.ts.

import { el } from "@/lib/dom";
import { columnHeading } from "./scroll-table";
import "./plain-table.css";

type Cell = string | Node;

/** numbers: all columns after the first are numbers, so they stand on the right. */
export function plainTable(
  headings: readonly string[],
  rows: readonly (readonly Cell[])[],
  { numbers = false }: { numbers?: boolean } = {},
): HTMLElement {
  const align = numbers ? "num" : "";
  const row = ([first = "", ...others]: readonly Cell[]): HTMLElement => {
    const name = el("th", { attrs: { scope: "row" } });
    name.append(first);
    return el("tr", {}, [
      name,
      ...others.map((cell) => {
        const box = el("td", { className: align });
        box.append(cell);
        return box;
      }),
    ]);
  };
  return el("table", { className: "plain-table" }, [
    el("thead", {}, [
      el(
        "tr",
        {},
        headings.map((text, i) => columnHeading(text, i > 0 ? align : "")),
      ),
    ]),
    el("tbody", {}, rows.map(row)),
  ]);
}
