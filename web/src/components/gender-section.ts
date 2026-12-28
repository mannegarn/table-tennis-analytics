// A men's and a women's part of a page: a title, the two columns of the Ratings page, and small
// text below them. Every page makes its pairs with this, so they all look and slide the same. A
// page only gives the words and what is in the columns.
//
//   genderLists(columns, { title: "Biggest upsets", id: "upsets", hints: ["..."] }, pick, row, "None yet.")

import type { Gender } from "@/data/types";
import { el } from "@/lib/dom";
import { factList } from "./fact-rows";
import { type GenderPanel, type GenderSwitch, genderPanel } from "./gender-columns";
import { infoHint } from "./info-panel";
import "./gender-section.css";

export interface SectionText {
  /** Above the columns. Without one, the page has only this pair. */
  title?: string;
  /** Lets a link jump to it (#id). */
  id?: string;
  className?: string;
  /** Between the title and the columns, such as buttons. */
  tools?: Node | null;
  /** Right under the columns, such as "Show more". */
  more?: Node | null;
  /** Can have hundreds of rows. Then they slide smoothly, but Tab goes on into the other list. */
  long?: boolean;
  /** Small text at the end, e.g. on what is counted. */
  hints?: (string | Node | null)[];
}

export interface GenderSection {
  element: HTMLElement;
  /** To say how many are on a list: setCount(). */
  panels: Partial<Record<Gender, GenderPanel>>;
}

/**
 * Any content for the men and the women. columns: null if the page is about only one of them, such
 * as a women's league. Then content is null for the other one, and there is nothing to slide.
 */
export function genderSection(
  columns: GenderSwitch | null,
  { title, id, className = "", tools = null, more = null, long = !title, hints = [] }: SectionText,
  content: (gender: Gender) => HTMLElement | null,
): GenderSection {
  const panel = (gender: Gender): GenderPanel | undefined => {
    const own = content(gender);
    return own ? genderPanel(gender, own, title) : undefined;
  };
  const [men, women] = [panel("men"), panel("women")];
  // On a page with many pairs, Tab would slide them all to and fro.
  const pair =
    columns && men && women
      ? columns.add({ men, women }, { skipBack: !long }).element
      : el("div", { className: "boards is-alone" }, [men?.section ?? null, women?.section ?? null]);
  const element = el("section", { className: `gender-section ${className}`.trim(), attrs: id ? { id } : {} }, [
    title ? el("h2", { text: title }) : null,
    tools,
    pair,
    more,
    ...hints.map((hint) => (typeof hint === "string" ? infoHint(hint) : hint)),
  ]);
  return { element, panels: { ...(men ? { men } : {}), ...(women ? { women } : {}) } };
}

/** One line per item. empty is said when there are none. */
export function genderLists<T>(
  columns: GenderSwitch | null,
  text: SectionText,
  pick: (gender: Gender) => T[],
  row: (item: T, gender: Gender) => HTMLElement,
  empty: string,
): HTMLElement {
  return genderSection(columns, text, (gender) => factList(pick(gender), (item) => row(item, gender), empty)).element;
}
