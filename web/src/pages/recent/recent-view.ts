// The last 30 days, a tab each: singles titles, wins, biggest rating rises and drops, and biggest upsets.
//
// All of it comes from recent.json (app/lib/recent.py).

import { BEFORE_AND_AFTER, changeLists } from "@/components/change-lists";
import { beat, changeRow, factLines, factParts, factRow, nameLink, upsetRow } from "@/components/fact-rows";
import type { GenderSwitch } from "@/components/gender-columns";
import { listTabs, type PageList } from "@/components/list-tabs";
import { oddsText } from "@/components/match-odds";
import { thinLink } from "@/components/thin-link";
import type { Gender, RecentData, RecentTitle } from "@/data/types";
import { el } from "@/lib/dom";
import { capitalise, formatChance, formatDates, formatLongDates, formatPercent, formatWhole } from "@/lib/format";
import { eventUrl, h2hUrl, playerUrl } from "@/lib/links";
import { mostWins, ratedOnly, winShare } from "@/stats/player-lists";
import { recordText } from "@/stats/players";

function hero(data: RecentData): HTMLElement {
  const tile = (label: string, value: number): HTMLElement =>
    el("div", { className: "hero-tile" }, [
      el("strong", { className: "num", text: formatWhole(value) }),
      el("span", { className: "hero-tile-label", text: label }),
    ]);
  const titles = data.titles.reduce((n, t) => n + (t.men ? 1 : 0) + (t.women ? 1 : 0), 0);
  return el("section", { className: "page-head" }, [
    el("h1", { text: `Last ${data.days} days` }),
    el("p", { className: "lead", text: `${formatLongDates(data.from, data.to)}.` }),
    el("div", { className: "controls hero-tiles" }, [
      tile("rated matches", data.matches),
      tile("players", data.players),
      tile(titles === 1 ? "singles title" : "singles titles", titles),
    ]),
  ]);
}

/** One title: the winner, the event and the final, each with a link of its own. */
function titleRow({ event, event_sk, start, end, ...finals }: RecentTitle, gender: Gender): HTMLElement {
  const final = finals[gender];
  if (!final) return el("span"); // Only for the types: titles() leaves these out.
  const { winner, loser, score } = final;
  const result = score
    ? thinLink(
        capitalise(beat(loser.name, score)),
        h2hUrl(winner.player_sk, loser.player_sk),
        `Compare ${winner.name} and ${loser.name}`,
      )
    : `${loser.name} could not play or finish the final`;
  return el(
    "div",
    { className: "fact-row" },
    factParts({
      player: winner,
      gender,
      name: nameLink(winner, playerUrl(winner.player_sk)),
      medal: "gold",
      line: thinLink(event, eventUrl(event_sk)),
      notes: [result, oddsText(final), formatDates(start, end)].filter(Boolean),
    }),
  );
}

const titles = (data: RecentData): PageList =>
  factLines({
    id: "titles",
    tab: "Titles",
    intro: "Who won the singles events that ended in this period.",
    plainIntro: true,
    of: ["title", "titles"],
    order: "newest first",
    places: false,
    // Not every event has a final for both.
    pick: (gender) => data.titles.filter((title) => title[gender]),
    playersOf: (title, gender) => title[gender]?.winner.player_sk ?? [],
    row: titleRow,
    empty: "No singles event finished in this period.",
  });

const wins = (data: RecentData): PageList =>
  factLines({
    id: "wins",
    tab: "Wins",
    intro: "The most won matches in this period.",
    plainIntro: true,
    of: ["player", "players"],
    order: "most wins first",
    hints: [`Players with ${data.min_matches} or more matches in this period.`],
    pick: (gender) => mostWins(data[gender].players),
    playersOf: ({ player }) => player.player_sk,
    row: (row, gender, place) =>
      factRow(
        {
          player: row.player,
          gender,
          place,
          value: formatWhole(row.wins),
          valueNote: row.wins === 1 ? "win" : "wins",
          notes: [`${recordText(row)}, ${formatPercent(100 * winShare(row))} won`],
        },
        playerUrl(row.player.player_sk),
      ),
    empty: "None in this period.",
  });

const changes = (data: RecentData): PageList[] =>
  changeLists({
    when: "in this period",
    pick: (gender) => ratedOnly(data[gender].players),
    playersOf: ({ player }) => player.player_sk,
    change: BEFORE_AND_AFTER,
    row: (row, gender, place) => changeRow(row, gender, playerUrl(row.player.player_sk), place),
    hint: `Players with ${data.min_matches} or more matches in this period, and a ± of ${data.max_rd} or less before the first one.`,
    empty: "None in this period.",
  });

const upsets = (data: RecentData): PageList =>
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
    row: (upset, gender, place) => upsetRow(upset, gender, formatChance(upset.chance), place),
    empty: "None in this period.",
  });

export function recentPage(data: RecentData, columns: GenderSwitch): HTMLElement[] {
  const head = hero(data);
  return [head, listTabs(columns, [titles(data), wins(data), ...changes(data), upsets(data)], { head }).element];
}
