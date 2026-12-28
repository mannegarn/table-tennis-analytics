// The last 30 days: singles titles, biggest rating rises and biggest upsets.
//
// All of it comes from recent.json (app/lib/recent.py).

import { beat, factParts, nameLink, riseRow, upsetRow } from "@/components/fact-rows";
import type { GenderSwitch } from "@/components/gender-columns";
import { genderLists } from "@/components/gender-section";
import { thinLink } from "@/components/thin-link";
import type { Gender, RecentData, RecentRise, RecentTitle } from "@/data/types";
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
  return el("section", { className: "table-hero" }, [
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
      line: thinLink(event, eventUrl(event_sk)),
      notes: [result, formatDates(start, end)],
    }),
  );
}

function titles(data: RecentData, columns: GenderSwitch): HTMLElement {
  return genderLists(
    columns,
    { title: "Singles titles", id: "titles" },
    // Not every event has a final for both.
    (gender) => data.titles.filter((title) => title[gender]),
    titleRow,
    "No singles event finished in this period.",
  );
}

function rises(data: RecentData, columns: GenderSwitch): HTMLElement {
  const row = (r: RecentRise, gender: Gender): HTMLElement => riseRow(r, gender, playerUrl(r.player.player_sk));
  return genderLists(
    columns,
    {
      title: "Biggest rises",
      id: "rises",
      hints: [
        `Players with ${data.min_rise_matches} or more matches in this period, and a sure rating (± of ${data.max_rd} or less) before the first one.`,
      ],
    },
    (gender) => data[gender].rises,
    row,
    "None in this period.",
  );
}

function upsets(data: RecentData, columns: GenderSwitch): HTMLElement {
  return genderLists(
    columns,
    {
      title: "Biggest upsets",
      id: "upsets",
      hints: [
        `The percentage is the win chance the winner had before the match. Only matches where both ratings were sure (± of ${data.max_rd} or less) count. Open a match to compare the two players.`,
      ],
    },
    (gender) => data[gender].upsets,
    (upset, gender) => upsetRow(upset, gender, formatChance(upset.chance)),
    "None in this period.",
  );
}

export function recentPage(data: RecentData, columns: GenderSwitch): HTMLElement[] {
  return [hero(data), titles(data, columns), rises(data, columns), upsets(data, columns)];
}
