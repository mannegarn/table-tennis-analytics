// The best of one year, a tab each: singles titles, wins, matches, win rate, and the biggest
// rating rises and drops. The chosen year is in the address (?year=2024), and stays when you go to another tab.
//
// All of it comes from years.json (app/lib/years.py). The order of the lists: stats/player-lists.ts.

import { BEFORE_AND_AFTER, changeLists } from "@/components/change-lists";
import { choiceGroup } from "@/components/choice-group";
import { controlRow } from "@/components/control-row";
import { changeRow, factLines } from "@/components/fact-rows";
import type { GenderSwitch } from "@/components/gender-columns";
import { listTabs, type PageList } from "@/components/list-tabs";
import { personIn, RECORD_WORDS, recordLine, titleLine } from "@/components/player-lines";
import type { YearData, YearPlayer, YearsData } from "@/data/types";
import { readChoice, saveChoice } from "@/lib/address";
import { el } from "@/lib/dom";
import { countOf, formatLongDate, formatWhole } from "@/lib/format";
import { yearMatchesUrl } from "@/lib/links";
import { bestRates, mostMatches, mostWins, ratedOnly } from "@/stats/player-lists";
import { usualYear } from "./usual-year";

function yearLists(data: YearsData, year: YearData): PageList[] {
  const person = personIn(data.players);
  const isFirst = year === data.years.at(-1);
  const regulars = `Players with ${data.min_matches} or more matches in the year.`;
  const of = ["player", "players"] as const;

  const matchesOf = (player: string): string => yearMatchesUrl(player, year.year);
  const lineOf = (key: keyof typeof RECORD_WORDS) => recordLine<YearPlayer>(person, RECORD_WORDS[key], matchesOf);

  return [
    factLines({
      id: "titles",
      tab: "Titles",
      intro: `The most singles titles in ${year.year}.`,
      plainIntro: true,
      of,
      order: "most titles first",
      hints: [
        "Every won singles final counts as one title, whether it is a big event or a small one. Open a line to see them.",
      ],
      pick: (gender) => year[gender].titles,
      playersOf: ({ player }) => player,
      row: titleLine(person),
    }),
    factLines({
      id: "wins",
      tab: "Wins",
      intro: `The most won matches in ${year.year}.`,
      plainIntro: true,
      of,
      order: "most wins first",
      hints: [`${regulars} Open a line to see the matches.`],
      pick: (gender) => mostWins(year[gender].players),
      playersOf: ({ player }) => player,
      row: lineOf("wins"),
    }),
    factLines({
      id: "matches",
      tab: "Matches",
      intro: `The most rated matches in ${year.year}.`,
      plainIntro: true,
      of,
      order: "most matches first",
      hints: [`${regulars} Open a line to see the matches.`],
      pick: (gender) => mostMatches(year[gender].players),
      playersOf: ({ player }) => player,
      row: lineOf("matches"),
    }),
    factLines({
      id: "win-rate",
      tab: "Win rate",
      intro: `The highest win rates in ${year.year}.`,
      plainIntro: true,
      of,
      order: "highest win rate first",
      hints: [
        `${regulars} It does not say how strong the opponents were: some play only in one national league. Open a line to see the matches.`,
      ],
      pick: (gender) => bestRates(year[gender].players),
      playersOf: ({ player }) => player,
      row: lineOf("rate"),
    }),
    ...changeLists({
      when: `in ${year.year}`,
      pick: (gender) => ratedOnly(year[gender].players),
      playersOf: ({ player }) => player,
      change: BEFORE_AND_AFTER,
      row: (row, gender, place) =>
        changeRow({ ...row, player: person(row.player) }, gender, matchesOf(row.player), place),
      hint: `From the rating before the first match of the year to the one after the last. ${regulars} They also needed a ± of ${data.max_rd} or less before the first one.`,
      empty: isFirst ? `The ratings start in ${year.year}, so nobody had one before it.` : "None yet.",
    }),
  ];
}

export function yearsPage(data: YearsData, columns: GenderSwitch): HTMLElement[] {
  const usual = usualYear(data.years);
  const names = data.years.map(({ year }) => year);
  const start = readChoice("year", names, usual);
  const yearOf = (name: string): YearData | undefined => data.years.find(({ year }) => year === name);
  const listsOf = (name: string): PageList[] => {
    const year = yearOf(name);
    return year ? yearLists(data, year) : [];
  };

  const title = el("h1");
  const lead = el("p", { className: "lead", attrs: { "aria-live": "polite" } });
  const describe = (name: string): void => {
    const year = yearOf(name);
    if (!year) return;
    title.textContent = `Best of ${name}`;
    document.title = `Best of ${name} · PingPongStats`;
    const until = year === data.years[0] ? `, up to ${formatLongDate(year.to)}` : "";
    lead.textContent = `${formatWhole(year.matches)} rated matches, ${formatWhole(year.players)} players and ${countOf(year.finals, "singles final", "singles finals")}${until}.`;
  };
  describe(start);
  const choice = choiceGroup(
    "Year",
    names.map((year) => ({ value: year, label: year })),
    start,
    (year) => {
      saveChoice("year", year, usual);
      describe(year);
      lists.redraw(listsOf(year));
    },
  );
  const head = el("section", { className: "page-head" }, [
    title,
    lead,
    el("div", { className: "controls" }, [controlRow("Year", choice.element)]),
  ]);
  const lists = listTabs(columns, listsOf(start), { head });
  return [head, lists.element];
}
