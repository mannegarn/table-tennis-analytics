// The last 30 days: singles titles, biggest rating rises and biggest upsets.
//
// All of it comes from recent.json (app/lib/recent.py).

import { beat, factRow, genderLists, upsetRow } from "@/components/fact-rows";
import { infoHint, infoPanel } from "@/components/info-panel";
import { countryFlag, nameWithFlag } from "@/components/player-ui";
import type { Gender, RecentData, RecentRise, RecentTitle } from "@/data/types";
import { el } from "@/lib/dom";
import { capitalise, formatChance, formatDates, formatLongDates, formatWhole } from "@/lib/format";
import { playerUrl } from "@/lib/links";
import { GENDER_LABEL } from "@/stats/players";

/** From the two rounded ratings shown beside it, so the sum always adds up. */
export const rise = (r: Pick<RecentRise, "before" | "after">): string =>
  `+${Math.round(r.after) - Math.round(r.before)}`;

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

function titles(data: RecentData): HTMLElement {
  const winner = (gender: Gender, title: RecentTitle["men"]): HTMLElement =>
    el("div", { className: "title-winner" }, [
      el("span", { className: "title-gender", text: GENDER_LABEL[gender] }),
      title
        ? el("a", { attrs: { href: playerUrl(title.winner.player_sk) } }, [
            nameWithFlag(title.winner.name, title.winner),
          ])
        : el("span", { text: "–" }),
      title
        ? el("small", {
            text: title.score
              ? capitalise(beat(title.loser.name, title.score))
              : `${title.loser.name} could not play or finish the final`,
          })
        : null,
    ]);
  const row = (t: RecentTitle): HTMLElement =>
    el("li", {}, [
      el("div", { className: "title-event" }, [
        t.iso ? countryFlag(t.iso, 28) : el("span"),
        el("b", { text: t.event }),
        el("small", { text: formatDates(t.start, t.end) }),
      ]),
      winner("men", t.men),
      winner("women", t.women),
    ]);
  return infoPanel(
    "Singles titles",
    [
      data.titles.length > 0
        ? el("ul", { className: "title-list" }, data.titles.map(row))
        : infoHint("No singles event finished in this period."),
    ],
    { id: "titles" },
  );
}

function rises(data: RecentData): HTMLElement {
  const row = (r: RecentRise, gender: Gender): HTMLElement =>
    factRow(
      {
        player: r.player,
        gender,
        value: rise(r),
        notes: [`From ${formatWhole(r.before)} to ${formatWhole(r.after)}, ${r.matches} matches`],
      },
      playerUrl(r.player.player_sk),
      "is-rise",
    );
  return infoPanel(
    "Biggest rises",
    [
      genderLists((gender) => data[gender].rises, row, "None in this period."),
      infoHint(
        `Players with ${data.min_rise_matches} or more matches in this period, and a rating with a ± of ${data.max_rd} or less before it.`,
      ),
    ],
    { id: "rises" },
  );
}

function upsets(data: RecentData): HTMLElement {
  return infoPanel(
    "Biggest upsets",
    [
      genderLists(
        (gender) => data[gender].upsets,
        (upset, gender) => upsetRow(upset, gender, formatChance(upset.chance)),
        "None in this period.",
      ),
      infoHint(
        `The percentage is the winner's chance before the match. Both ratings had a ± of ${data.max_rd} or less. Open one to compare the two.`,
      ),
    ],
    { id: "upsets" },
  );
}

export function recentPage(data: RecentData): HTMLElement[] {
  return [hero(data), titles(data), rises(data), upsets(data)];
}
