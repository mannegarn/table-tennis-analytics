// The last 30 days, a tab each: singles titles, biggest rating rises and biggest upsets.
//
// All of it comes from recent.json (app/lib/recent.py).

import { beat, changeRow, factLines, factParts, hasRise, nameLink, upsetRow } from "@/components/fact-rows";
import type { GenderSwitch } from "@/components/gender-columns";
import { listTabs, type PageList } from "@/components/list-tabs";
import { thinLink } from "@/components/thin-link";
import type { Gender, RecentData, RecentTitle } from "@/data/types";
import { el } from "@/lib/dom";
import { capitalise, formatChance, formatDates, formatLongDates, formatWhole } from "@/lib/format";
import { eventUrl, h2hUrl, playerUrl } from "@/lib/links";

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
      notes: [result, formatDates(start, end)],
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
    row: titleRow,
    empty: "No singles event finished in this period.",
  });

const risers = (data: RecentData): PageList =>
  factLines({
    id: "risers",
    explained: "ratings",
    tab: "Risers",
    intro: "Whose rating rose the most in this period.",
    plainIntro: true,
    of: ["player", "players"],
    order: "biggest rise first",
    hints: [
      `Players with ${data.min_rise_matches} or more matches in this period, and a sure rating (± of ${data.max_rd} or less) before the first one.`,
    ],
    pick: (gender) => data[gender].rises.filter(hasRise),
    row: (rise, gender, place) => changeRow(rise, gender, playerUrl(rise.player.player_sk), place),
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
      `The percentage is the win chance the winner had before the match. Only matches where both ratings were sure (± of ${data.max_rd} or less) count. Open a match to compare the two players.`,
    ],
    pick: (gender) => data[gender].upsets,
    row: (upset, gender, place) => upsetRow(upset, gender, formatChance(upset.chance), place),
    empty: "None in this period.",
  });

export function recentPage(data: RecentData, columns: GenderSwitch): HTMLElement[] {
  return [hero(data), listTabs(columns, [titles(data), risers(data), upsets(data)]).element];
}
