// The lists of ratings: the tab "Strongest" beside the win rates, and the ratings by sets and by
// points. A win rate does not know who the opponents were. A rating does.

import { lineList, type PageList } from "@/components/list-tabs";
import { formatWhole } from "@/lib/format";
import { isServeKind, type UnitKind } from "@/stats/match-kinds";
import { byStrength, listText, strengthOf, unitText } from "./lists";
import { percent, recordLine } from "./matches-popup";
import { type Choice, listClass, PLAYERS, playerLine } from "./player-line";

const ORDER = "strongest first";

/** Null for a list without ratings, such as against left-handers. */
export function strongest(choice: Choice): PageList | null {
  const { data, key } = choice;
  const { strongest: words, counted } = listText(key);
  const list = data.lists[key];
  const rows = { men: byStrength(list.men), women: byStrength(list.women) };
  if (!words || rows.men.length + rows.women.length === 0) return null;
  return lineList({
    id: "strongest",
    tab: "Strongest",
    intro: words.intro,
    of: PLAYERS,
    order: ORDER,
    hints: [
      words.note,
      `Players need ${formatWhole(list.minimum)} or more ${counted}, and a match in the last ${data.active_days} days.`,
    ],
    pick: (gender) => rows[gender],
    className: listClass(key),
    line: (row, gender, index, added) => {
      const strength = strengthOf(row) ?? 0;
      return playerLine(choice, row.player, gender, index, added, {
        ...(isServeKind(key)
          ? { value: percent(strength) }
          : { value: formatWhole(strength), valueNote: `±${formatWhole(row.rd ?? 0)}` }),
        line: recordLine(row, key),
        notes: [`${percent(row.rate)} won`],
      });
    },
  });
}

/** The ratings by sets or by points, the only list of that choice. */
export function strongestByUnit({ data, open }: Pick<Choice, "data" | "open">, key: UnitKind): PageList {
  const list = data.units[key];
  const words = unitText(key);
  return lineList({
    id: "strongest",
    tab: "Strongest",
    intro: words?.intro ?? "",
    of: PLAYERS,
    order: ORDER,
    hints: [
      `${words?.note ?? ""} These are the best ${list.men.length} men and ${list.women.length} women with ${list.minimum} or more matches, and one in the last ${data.active_days} days.`,
    ],
    pick: (gender) => list[gender],
    className: listClass(key),
    line: ({ player, rating, won, played }, gender, index, added) =>
      playerLine({ data, open, key }, player, gender, index, added, {
        value: formatWhole(rating),
        line: `${formatWhole(won)} of ${formatWhole(played)} ${key} won`,
        notes: [`${percent((100 * won) / played)} won`],
      }),
  });
}
