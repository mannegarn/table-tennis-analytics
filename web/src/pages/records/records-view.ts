// The records of all years: number ones, titles against the odds, biggest upsets and longest
// winning streaks. All of it comes from records.json (app/lib/records.py).

import { genderLists, upsetRow } from "@/components/fact-rows";
import { heroTile, infoHint, infoPanel } from "@/components/info-panel";
import { thinLink } from "@/components/thin-link";
import type { Gender, RecordsData, RecordTitle } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatDate, formatDates, formatDecimal, formatWhole } from "@/lib/format";
import { eventUrl, finalsUrl } from "@/lib/links";
import { GENDER_OWN, GENDERS } from "@/stats/players";
import { roundName } from "@/stats/rounds";
import { numberOnes } from "./number-one";
import { matchLines, openLine } from "./open-line";
import { streaks } from "./streaks";

/** Always one decimal, as most of these chances are below 5%. */
const smallChance = (chance: number): string => `${formatDecimal(chance * 100)}%`;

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
    {
      player,
      gender,
      value: smallChance(chance),
      line: event,
      notes: [`${formatDate(date)}, ${countOf(wins.length, "win", "wins")}`],
    },
    [
      matchLines(
        wins.map((win) => ({
          player_sk: player.player_sk,
          opponent_sk: win.loser.player_sk,
          label: roundName(win.round) ?? "",
          text: win.loser.name,
          score: win.score,
          chance: win.chance,
        })),
      ),
      // Not in the line itself: a tap there opens and closes it.
      el("p", { className: "title-link" }, [thinLink(`All matches of ${event}`, eventUrl(event_sk))]),
    ],
  );
}

function titles(data: RecordsData): HTMLElement {
  return infoPanel(
    "Titles against the odds",
    [
      genderLists((gender) => data[gender].titles, titleRow, "None yet."),
      infoHint(
        "The percentage is the chance of winning every match on the way: the win chances before each match, multiplied. Open a title to see them. It covers the Olympic Games, World Championships, World Cup, Grand Smashes, WTT Finals and Champions events. Titles with a rating on the way that had a ± above 100 are left out. Group matches do not count.",
      ),
      el("p", { className: "more-link" }, [
        el("a", { text: "All singles finals, and who won the most", attrs: { href: finalsUrl() } }),
      ]),
    ],
    { id: "titles" },
  );
}

function upsets(data: RecordsData): HTMLElement {
  return infoPanel(
    "Biggest upsets",
    [
      genderLists(
        (gender) => data[gender].upsets,
        (upset, gender) => upsetRow(upset, gender, smallChance(upset.chance)),
        "None yet.",
      ),
      infoHint(
        `The percentage is the winner's chance before the match. Both ratings had a ± of ${data.max_rd} or less. Open one to compare the two.`,
      ),
    ],
    { id: "upsets" },
  );
}

export function recordsPage(data: RecordsData): HTMLElement[] {
  return [hero(data), numberOnes(data), titles(data), upsets(data), streaks(data)];
}
