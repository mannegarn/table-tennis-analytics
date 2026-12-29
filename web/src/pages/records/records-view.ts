// The records of all years, a tab each: number ones, titles against the odds, biggest upsets and
// longest winning streaks. All of it comes from records.json (app/lib/records.py).

import { CHANCE_NOTE, factLines, factParts, upsetRow } from "@/components/fact-rows";
import type { GenderSwitch } from "@/components/gender-columns";
import { heroTile } from "@/components/info-panel";
import { listTabs, type PageList } from "@/components/list-tabs";
import { openLine, smallChance, titleWins } from "@/components/open-line";
import { thinLink } from "@/components/thin-link";
import type { Gender, RecordsData, RecordTitle } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatChance, formatDate, formatDates, formatWhole } from "@/lib/format";
import { eventUrl, finalsUrl } from "@/lib/links";
import { GENDER_OWN, GENDERS } from "@/stats/players";
import { numberOnes } from "./number-one";
import { streaks } from "./streaks";

function hero(data: RecordsData): HTMLElement {
  return el("section", { className: "table-hero" }, [
    el("h1", { text: "Records" }),
    el("p", { className: "lead", text: `${formatDates(data.from, data.to)}.` }),
    el(
      "div",
      { className: "controls hero-tiles" },
      GENDERS.map((gender) => {
        const { player, rating, date } = data[gender].highest;
        return heroTile({
          label: `Top ${GENDER_OWN[gender]} rating`,
          value: formatWhole(rating),
          note: `${player.name}, ${formatDate(date)}`,
        });
      }),
    ),
  ]);
}

/** One title: a line that opens to show every win on the way. */
function titleRow(title: RecordTitle, gender: Gender, place?: number): HTMLElement {
  const { player, event, event_sk, date, chance, wins } = title;
  return openLine(
    factParts({
      player,
      gender,
      place,
      medal: "gold",
      value: smallChance(chance),
      valueNote: CHANCE_NOTE,
      line: event,
      notes: [`${formatDate(date)}, ${countOf(wins.length, "win", "wins")}`],
    }),
    () => [
      titleWins(player.player_sk, wins),
      // Not in the line itself: a tap there opens and closes it.
      el("p", { className: "title-link" }, [thinLink(`All matches of ${event}`, eventUrl(event_sk))]),
    ],
  );
}

const titles = (data: RecordsData): PageList =>
  factLines({
    id: "titles",
    tab: "Unlikely titles",
    intro: "Big singles titles that were won against the odds.",
    of: ["title", "titles"],
    order: "lowest chance first",
    hints: [
      `The percentage is the chance the player had of winning every match on the way: the win chances of those matches, multiplied. Open a title to see them. Group matches do not count.`,
      `The list covers the Olympic Games, World Championships, World Cup, Grand Smashes, WTT Finals and Champions events, and only titles where every rating on the way was sure (± of ${data.max_rd} or less).`,
      el("p", { className: "more-link" }, [
        el("a", { text: "All singles finals, and who won the most", attrs: { href: finalsUrl() } }),
      ]),
    ],
    pick: (gender) => data[gender].titles,
    row: titleRow,
  });

const upsets = (data: RecordsData): PageList =>
  factLines({
    id: "upsets",
    tab: "Upsets",
    intro: `Matches won with a chance of ${formatChance(data.max_upset_chance)} or less.`,
    of: ["upset", "upsets"],
    order: "biggest upset first",
    hints: [
      `The percentage is the win chance the winner had before the match. Only matches where both ratings were sure (± of ${data.max_rd} or less) count. Open a match to compare the two players.`,
    ],
    pick: (gender) => data[gender].upsets,
    row: (upset, gender, place) => upsetRow(upset, gender, smallChance(upset.chance), place),
  });

export function recordsPage(data: RecordsData, columns: GenderSwitch): HTMLElement[] {
  return [hero(data), listTabs(columns, [numberOnes(data), titles(data), upsets(data), streaks(data)]).element];
}
