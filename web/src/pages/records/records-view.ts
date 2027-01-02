// The records of all years, a tab each: number ones, titles against the odds, biggest upsets and
// longest streaks. All of it comes from records.json (app/lib/records.py).

import { choiceGroup } from "@/components/choice-group";
import { CHANCE_NOTE, factLines, factParts, upsetRow } from "@/components/fact-rows";
import type { GenderSwitch } from "@/components/gender-columns";
import { heroTile } from "@/components/info-panel";
import { listTabs, type PageList } from "@/components/list-tabs";
import { openLine, smallChance, titleWins } from "@/components/open-line";
import { thinLink } from "@/components/thin-link";
import type { Gender, RecordsData, RecordTitle } from "@/data/types";
import { readChoice, saveChoice } from "@/lib/address";
import { el } from "@/lib/dom";
import { countOf, formatChance, formatDate, formatDates, formatWhole } from "@/lib/format";
import { eventUrl, finalsUrl } from "@/lib/links";
import { GENDER_OWN, GENDERS } from "@/stats/players";
import { numberOnes } from "./number-one";
import { streakChoice, streakInAddress, streaks } from "./streaks";

function hero(data: RecordsData): HTMLElement {
  return el("section", { className: "page-head" }, [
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

/** Which titles the list has (?titles=major). */
const TITLE_GROUPS = [
  { value: "all", label: "All titles", intro: "Singles titles, by the winner's chance beforehand.", has: () => true },
  {
    value: "wtt",
    label: "WTT only",
    intro: "WTT titles, by the winner's chance beforehand.",
    has: (title: RecordTitle) => title.wtt,
  },
  {
    value: "major",
    label: "Major titles",
    intro: "Major titles, by the winner's chance beforehand.",
    has: (title: RecordTitle) => title.major,
  },
] as const;
const TITLE_VALUES = TITLE_GROUPS.map(({ value }) => value);
type TitleGroup = (typeof TITLE_GROUPS)[number];
const titleGroup = (value: string): TitleGroup =>
  TITLE_GROUPS.find((group) => group.value === value) ?? TITLE_GROUPS[0];

const titles = (data: RecordsData, group: TitleGroup, tools: HTMLElement): PageList =>
  factLines({
    id: "titles",
    explained: "win-chance",
    tab: "Unlikely titles",
    intro: group.intro,
    plainIntro: true,
    tools,
    of: ["title", "titles"],
    order: "lowest chance first",
    hints: [
      `The percentage is the chance the player had of winning every match on the way: the win chances of those matches, multiplied. Open a title to see them. Group matches do not count.`,
      `Only titles with a rated match in every round, and a ± of ${data.max_rd} or less for all players on the way. Major titles are the Olympic Games, World Championships, World Cup, Grand Smashes, WTT Finals and Cup Finals, and the European and Asian Championships.`,
      el("p", { className: "more-link" }, [
        el("a", { text: "All winners of singles events", attrs: { href: finalsUrl() } }),
      ]),
    ],
    pick: (gender) => data[gender].titles.filter(group.has),
    playersOf: ({ player }) => player.player_sk,
    row: titleRow,
  });

const upsets = (data: RecordsData): PageList =>
  factLines({
    id: "upsets",
    explained: "win-chance",
    tab: "Upsets",
    intro: `Matches won with a chance of ${formatChance(data.max_upset_chance)} or less.`,
    of: ["upset", "upsets"],
    order: "biggest upset first",
    hints: [
      `The percentage is the winner's win chance before the match. Only matches where both players had a ± of ${data.max_rd} or less count. Open a match to compare the two players.`,
    ],
    pick: (gender) => data[gender].upsets,
    playersOf: ({ winner }) => winner.player_sk,
    row: (upset, gender, place) => upsetRow(upset, gender, smallChance(upset.chance), place),
  });

export function recordsPage(data: RecordsData, columns: GenderSwitch): HTMLElement[] {
  let group = titleGroup(readChoice("titles", TITLE_VALUES, "all"));
  const groups = choiceGroup("Which titles", TITLE_GROUPS, group.value, (value) => {
    group = titleGroup(value);
    saveChoice("titles", value, "all");
    lists.redraw(pageLists());
  });
  let streakKind = streakInAddress();
  const streakKinds = streakChoice((kind) => {
    streakKind = kind;
    lists.redraw(pageLists());
  });
  const pageLists = (): PageList[] => [
    numberOnes(data),
    titles(data, group, groups.element),
    upsets(data),
    streaks(data, streakKind, streakKinds),
  ];
  const head = hero(data);
  const lists = listTabs(columns, pageLists(), { head });
  return [head, lists.element];
}
