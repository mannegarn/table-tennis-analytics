// The last 30 days: singles titles, biggest rating rises and biggest upsets.
//
// All of it comes from recent.json (app/lib/recent.py).

import { infoHint, infoPair, infoPanel } from "@/components/info-panel";
import { avatar, countryFlag, nameWithFlag } from "@/components/player-ui";
import type { Gender, RecentData, RecentRise, RecentTitle, RecentUpset } from "@/data/types";
import { el } from "@/lib/dom";
import {
  capitalise,
  formatChance,
  formatDate,
  formatDates,
  formatLongDates,
  formatScore,
  formatWhole,
} from "@/lib/format";
import { h2hUrl, playerUrl } from "@/lib/links";
import { GENDER_LABEL, GENDERS } from "@/stats/players";

/** From the two rounded ratings shown beside it, so the sum always adds up. */
export const rise = (r: Pick<RecentRise, "before" | "after">): string =>
  `+${Math.round(r.after) - Math.round(r.before)}`;

/** "beat Truls Möregårdh 4–1". \u2060 is an invisible joiner: it keeps "4–1" on one line. */
const beat = (loser: string, score: string | null): string =>
  `beat ${loser} ${formatScore(score).replace("–", "\u2060–\u2060")}`.trim();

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

function section(id: string, title: string, parts: (HTMLElement | null)[]): HTMLElement {
  return infoPanel(title, parts, { className: "recent-part", id });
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
  return section("titles", "Singles titles", [
    data.titles.length > 0
      ? el("ul", { className: "title-list" }, data.titles.map(row))
      : infoHint("No singles event finished in this period."),
  ]);
}

/** Men and women side by side. */
function pair<T>(
  data: RecentData,
  pick: (list: RecentData[Gender]) => T[],
  row: (item: T, gender: Gender) => HTMLElement,
): HTMLElement {
  return infoPair(
    GENDERS.map((gender) => {
      const items = pick(data[gender]);
      return el("div", {}, [
        el("h3", { text: GENDER_LABEL[gender] }),
        items.length > 0
          ? el(
              "ol",
              { className: "link-list" },
              items.map((item) => el("li", {}, [row(item, gender)])),
            )
          : infoHint("None in this period."),
      ]);
    }),
  );
}

function rises(data: RecentData): HTMLElement {
  const row = (r: RecentRise, gender: Gender): HTMLElement =>
    el("a", { className: "recent-row", attrs: { href: playerUrl(r.player.player_sk) } }, [
      avatar(r.player, gender, 44),
      el("span", { className: "recent-who" }, [
        nameWithFlag(r.player.name, r.player),
        el("small", { text: `From ${formatWhole(r.before)} to ${formatWhole(r.after)}, ${r.matches} matches` }),
      ]),
      el("strong", { className: "num is-rise", text: rise(r) }),
    ]);
  return section("rises", "Biggest rises", [
    pair(data, (list) => list.rises, row),
    infoHint(
      `Players with ${data.min_rise_matches} or more matches in this period, and a rating with a ± of ${data.max_rd} or less before it.`,
    ),
  ]);
}

function upsets(data: RecentData): HTMLElement {
  const row = (u: RecentUpset, gender: Gender): HTMLElement =>
    el("a", { className: "recent-row", attrs: { href: h2hUrl(u.winner.player_sk, u.loser.player_sk) } }, [
      avatar(u.winner, gender, 44),
      el("span", { className: "recent-who" }, [
        nameWithFlag(u.winner.name, u.winner),
        el("span", { className: "recent-beat", text: beat(u.loser.name, u.score) }),
        el("small", { text: `${formatDate(u.date)}, ${u.event}` }),
      ]),
      el("strong", { className: "num", text: formatChance(u.chance) }),
    ]);
  return section("upsets", "Biggest upsets", [
    pair(data, (list) => list.upsets, row),
    infoHint(
      `The percentage is the winner's chance before the match. Both ratings had a ± of ${data.max_rd} or less. Open one to compare the two.`,
    ),
  ]);
}

export function recentPage(data: RecentData): HTMLElement[] {
  return [hero(data), titles(data), rises(data), upsets(data)];
}
