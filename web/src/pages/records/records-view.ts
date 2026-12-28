// The records of all years: number ones, titles against the odds, biggest upsets and longest
// winning streaks. All of it comes from records.json (app/lib/records.py).

import { CHANCE_NOTE, factParts, upsetRow } from "@/components/fact-rows";
import type { GenderSwitch } from "@/components/gender-columns";
import { heroTile, infoHint, infoPanel } from "@/components/info-panel";
import { openLine, smallChance, titleWins } from "@/components/open-line";
import { slidingLists } from "@/components/sliding-lists";
import { thinLink } from "@/components/thin-link";
import type { Gender, RecordsData, RecordTitle } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatDate, formatDates, formatWhole } from "@/lib/format";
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
          label: `Highest ${GENDER_OWN[gender]} rating`,
          value: formatWhole(rating),
          note: `${player.name}, ${formatDate(date)}`,
        });
      }),
    ),
  ]);
}

/** One title: a line that opens to show every win on the way. */
function titleRow({ player, event, event_sk, date, chance, wins }: RecordTitle, gender: Gender): HTMLElement {
  return openLine(
    factParts({
      player,
      gender,
      value: smallChance(chance),
      valueNote: CHANCE_NOTE,
      line: event,
      notes: [`${formatDate(date)}, ${countOf(wins.length, "win", "wins")}`],
    }),
    [
      titleWins(player.player_sk, wins),
      // Not in the line itself: a tap there opens and closes it.
      el("p", { className: "title-link" }, [thinLink(`All matches of ${event}`, eventUrl(event_sk))]),
    ],
  );
}

function titles(data: RecordsData, columns: GenderSwitch): HTMLElement {
  return infoPanel(
    "Titles against the odds",
    [
      slidingLists(columns, (gender) => data[gender].titles, titleRow, "None yet."),
      infoHint(
        "The percentage is the chance the player had of winning every match on the way to the title. Open a title to see those matches.",
      ),
      infoHint(
        `It is the win chances of those matches, multiplied. Group matches do not count. The list covers the Olympic Games, World Championships, World Cup, Grand Smashes, WTT Finals and Champions events, and only titles where every rating on the way was sure (± of ${data.max_rd} or less).`,
      ),
      el("p", { className: "more-link" }, [
        el("a", { text: "All singles finals, and who won the most", attrs: { href: finalsUrl() } }),
      ]),
    ],
    { id: "titles" },
  );
}

function upsets(data: RecordsData, columns: GenderSwitch): HTMLElement {
  return infoPanel(
    "Biggest upsets",
    [
      slidingLists(
        columns,
        (gender) => data[gender].upsets,
        (upset, gender) => upsetRow(upset, gender, smallChance(upset.chance)),
        "None yet.",
      ),
      infoHint(
        `The percentage is the win chance the winner had before the match. Only matches where both ratings were sure (± of ${data.max_rd} or less) count. Open a match to compare the two players.`,
      ),
    ],
    { id: "upsets" },
  );
}

export function recordsPage(data: RecordsData, columns: GenderSwitch): HTMLElement[] {
  return [hero(data), ...[numberOnes, titles, upsets, streaks].map((part) => part(data, columns))];
}
