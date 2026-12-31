// The lists of ratings: the tab "Strongest" beside the win rates, and the set-rating
// and points-rating. A win rate does not know who the opponents were. A rating does.

import { lineList, type PageList } from "@/components/list-tabs";
import type { BestRow } from "@/data/types";
import { formatWhole, formatWholeSigned } from "@/lib/format";
import type { UnitKind } from "@/stats/match-kinds";
import { byStrength, explainedBy, listText, unitText, withoutOwn } from "./lists";
import { percent, recordLine } from "./matches-popup";
import { type Choice, listClass, PLAYERS, playerLine } from "./player-line";

const ORDER = "strongest first";

/** Below the rating: how unsure it is, or how far it is from the match-rating or points-rating. */
const ratingNote = ({ rd = 0, change, change_rd = 0 }: BestRow): string =>
  change === undefined ? `±${formatWhole(rd)}` : `${formatWholeSigned(change)} ±${formatWhole(change_rd)}`;

/** Null for a list without ratings: some need a file that may not be there yet. */
export function strongest(choice: Choice): PageList | null {
  const { data, key, hideOwn, tools } = choice;
  const { strongest: words, counted } = listText(key);
  const list = data.lists[key];
  const rows = { men: byStrength(list.men), women: byStrength(list.women) };
  if (!words || rows.men.length + rows.women.length === 0) return null;
  return lineList({
    id: "strongest",
    explained: explainedBy(key),
    tab: "Strongest",
    intro: words.intro,
    of: PLAYERS,
    order: ORDER,
    tools,
    hints: [
      words.note,
      `Players need ${formatWhole(list.minimum)} or more ${counted}, and a match in the last ${data.active_days} days.`,
    ],
    pick: (gender) => withoutOwn(rows[gender], hideOwn),
    playersOf: ({ player }) => player,
    className: listClass(key),
    line: (row, gender, index, added) => {
      return playerLine(choice, row.player, gender, index, added, {
        value: formatWhole(row.rating),
        valueNote: ratingNote(row),
        line: recordLine(row, key),
        notes: [`${percent(row.rate)} won`],
      });
    },
  });
}

/** The set-rating or the points-rating, the only list of that choice. */
export function strongestByUnit({ data, open }: Pick<Choice, "data" | "open">, key: UnitKind): PageList {
  const list = data.units[key];
  const words = unitText(key);
  return lineList({
    id: "strongest",
    explained: explainedBy(key),
    tab: "Strongest",
    intro: words?.intro ?? "",
    of: PLAYERS,
    order: ORDER,
    hints: [
      `${words?.note ?? ""} These are the best ${list.men.length} men and ${list.women.length} women with ${list.minimum} or more matches, and one in the last ${data.active_days} days.`,
    ],
    pick: (gender) => list[gender],
    playersOf: ({ player }) => player,
    className: listClass(key),
    line: ({ player, rating, won, played }, gender, index, added) =>
      playerLine({ data, open, key }, player, gender, index, added, {
        value: formatWhole(rating),
        line: `${formatWhole(won)} of ${formatWhole(played)} ${key} won`,
        notes: [`${percent((100 * won) / played)} won`],
      }),
  });
}
