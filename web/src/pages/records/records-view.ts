// The records of all years: number ones, titles against the odds, biggest upsets and longest
// winning streaks. All of it comes from records.json (app/lib/records.py).

import { factParts, factRow, genderLists, upsetRow } from "@/components/fact-rows";
import { heroTile, infoHint, infoPanel } from "@/components/info-panel";
import type { Gender, RecordStreak, RecordsData, RecordTitle } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatChance, formatDate, formatDates, formatDecimal, formatScore, formatWhole } from "@/lib/format";
import { h2hUrl, playerUrl } from "@/lib/links";
import { GENDER_OWN, GENDERS } from "@/stats/players";
import { roundName } from "@/stats/rounds";
import { numberOnes } from "./number-one";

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
function titleRow(title: RecordTitle, gender: Gender): HTMLElement {
  const { player, event, date, chance, wins } = title;
  return el("details", { className: "title-run" }, [
    el(
      "summary",
      { className: "fact-row" },
      factParts({
        player,
        gender,
        value: smallChance(chance),
        line: event,
        notes: [`${formatDate(date)}, ${countOf(wins.length, "win", "wins")}`],
      }),
    ),
    el(
      "ol",
      { className: "run-wins" },
      wins.map((win) =>
        el("li", {}, [
          el("a", { attrs: { href: h2hUrl(player.player_sk, win.loser.player_sk) } }, [
            el("span", { className: "run-round", text: roundName(win.round) ?? "" }),
            el("span", { text: `${win.loser.name} ${formatScore(win.score)}` }),
            el("span", { className: "num", text: formatChance(win.chance) }),
          ]),
        ]),
      ),
    ),
  ]);
}

function titles(data: RecordsData): HTMLElement {
  return infoPanel(
    "Titles against the odds",
    [
      genderLists((gender) => data[gender].titles, titleRow, "None yet."),
      infoHint(
        "The percentage is the chance of winning every match on the way: the win chances before each match, multiplied. Open a title to see them. It covers the Olympic Games, World Championships, World Cup, Grand Smashes, WTT Finals and Champions events. Titles with a rating on the way that had a ± above 100 are left out. Group matches do not count.",
      ),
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

function streaks(data: RecordsData): HTMLElement {
  const row = ({ player, wins, from, to, ended_by }: RecordStreak, gender: Gender): HTMLElement =>
    factRow(
      {
        player,
        gender,
        value: countOf(wins, "win", "wins"),
        notes: [formatDates(from, to), ended_by ? `Ended by ${ended_by.name}` : "Not ended yet"],
      },
      playerUrl(player.player_sk),
    );
  return infoPanel(
    "Longest winning streaks",
    [
      genderLists((gender) => data[gender].streaks, row, "None yet."),
      infoHint("Rated singles matches won in a row, in every event and league. The best streak of each player."),
    ],
    { id: "streaks" },
  );
}

export function recordsPage(data: RecordsData): HTMLElement[] {
  return [hero(data), numberOnes(data), titles(data), upsets(data), streaks(data)];
}
