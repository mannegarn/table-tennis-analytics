// The best of one year, a tab each: singles titles, wins, matches, win rate, and the biggest
// rating rises and drops. The chosen year is in the address (?year=2024), and stays when you go to another tab.
//
// All of it comes from years.json (app/lib/years.py). The order of the lists: year-lists.ts.

import { choiceGroup } from "@/components/choice-group";
import { controlRow } from "@/components/control-row";
import { beat, changeRow, factLines, factParts, factRow } from "@/components/fact-rows";
import type { GenderSwitch } from "@/components/gender-columns";
import { listTabs, type PageList } from "@/components/list-tabs";
import { withMedal } from "@/components/medal";
import { openLine } from "@/components/open-line";
import { thinLink } from "@/components/thin-link";
import type { Gender, YearData, YearPlayer, YearsData, YearTitles } from "@/data/types";
import { readChoice, saveChoice } from "@/lib/address";
import { el } from "@/lib/dom";
import { capitalise, countOf, formatDate, formatLongDate, formatPercent, formatWhole } from "@/lib/format";
import { eventUrl, finalsUrl, h2hUrl, yearMatchesUrl } from "@/lib/links";
import { recordText } from "@/stats/players";
import { usualYear } from "./usual-year";
import { bestRates, biggestDrops, biggestRises, mostMatches, mostWins, type RatedPlayer, winShare } from "./year-lists";

const winRate = (player: YearPlayer): string => formatPercent(100 * winShare(player));

function yearLists(data: YearsData, year: YearData): PageList[] {
  // The export gives every player on a list, so this is only for the types.
  const person = (sk: string) =>
    data.players[sk] ?? { player_sk: sk, name: "Unknown", flag_url: null, photo_url: null };
  const isFirst = year === data.years.at(-1);
  const regulars = `Players with ${data.min_matches} or more matches in the year.`;
  const of = ["player", "players"] as const;

  /** A line that opens to show the won finals. */
  const titleRow = ({ player, finals, won }: YearTitles, gender: Gender, place?: number): HTMLElement => {
    const { name } = person(player);
    return openLine(
      factParts({
        player: person(player),
        gender,
        place,
        value: String(won.length),
        valueNote: won.length === 1 ? "title" : "titles",
        notes: [`${countOf(finals, "final", "finals")} played`],
      }),
      () => [
        el(
          "ul",
          { className: "won-finals" },
          won.map(({ event, event_sk, date, loser, score }) =>
            el("li", {}, [
              withMedal(el("span", {}, [thinLink(event, eventUrl(event_sk))]), "gold"),
              el("small", {}, [
                thinLink(
                  capitalise(beat(person(loser).name, score)),
                  h2hUrl(player, loser),
                  `Compare ${name} and ${person(loser).name}`,
                ),
                document.createTextNode(`, ${formatDate(date)}`),
              ]),
            ]),
          ),
        ),
        el("p", { className: "title-link" }, [thinLink(`All finals of ${name}`, finalsUrl(player))]),
      ],
    );
  };

  /** One number of a player. The line opens the matches of that year, where the same numbers stand on top. */
  const numberRow =
    (words: (player: YearPlayer) => { value: string; valueNote: string; note: string }) =>
    (row: YearPlayer, gender: Gender, place?: number): HTMLElement => {
      const { value, valueNote, note } = words(row);
      const player = person(row.player);
      return factRow({ player, gender, place, value, valueNote, notes: [note] }, yearMatchesUrl(row.player, year.year));
    };

  /** What Risers and Fallers share. */
  const changes = {
    of,
    plainIntro: true,
    explained: "ratings" as const,
    hints: [
      `From the rating before the first match of the year to the one after the last. ${regulars} Their rating had to be sure (± of ${data.max_rd} or less) before the first one.`,
    ],
    row: (row: RatedPlayer, gender: Gender, place?: number): HTMLElement =>
      changeRow({ ...row, player: person(row.player) }, gender, yearMatchesUrl(row.player, year.year), place),
    empty: isFirst ? `The ratings start in ${year.year}, so nobody had a sure one before it.` : "None yet.",
  };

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
      row: titleRow,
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
      row: numberRow((row) => ({
        value: formatWhole(row.wins),
        valueNote: "wins",
        note: `${recordText(row)}, ${winRate(row)} won`,
      })),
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
      row: numberRow((row) => ({
        value: formatWhole(row.matches),
        valueNote: "matches",
        note: `${recordText(row)}, ${winRate(row)} won`,
      })),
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
      row: numberRow((row) => ({ value: winRate(row), valueNote: "won", note: recordText(row) })),
    }),
    factLines({
      ...changes,
      id: "risers",
      tab: "Risers",
      intro: `Whose rating rose the most in ${year.year}.`,
      order: "biggest rise first",
      pick: (gender) => biggestRises(year[gender].players),
    }),
    factLines({
      ...changes,
      id: "fallers",
      tab: "Fallers",
      intro: `Whose rating fell the most in ${year.year}.`,
      order: "biggest drop first",
      pick: (gender) => biggestDrops(year[gender].players),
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
  const lists = listTabs(columns, listsOf(start));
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
  return [
    el("section", { className: "page-head" }, [
      title,
      lead,
      el("div", { className: "controls" }, [controlRow("Year", choice.element)]),
    ]),
    lists.element,
  ];
}
