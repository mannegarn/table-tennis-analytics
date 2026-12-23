// The last 30 days: singles titles, biggest rating rises and biggest upsets.
//
// All of it comes from recent.json (app/lib/recent.py). The Ratings page shows
// a short version as a strip under its header: recentStrip() below.

import { h2hUrl, playerUrl } from "./data";
import { el } from "./dom";
import { avatar, flag, formatDate, formatRatingWhole } from "./player-ui";
import type { Gender, RecentData, RecentPlayer, RecentRise, RecentTitle, RecentUpset } from "./types";

export const RECENT_URL = `${import.meta.env.BASE_URL}recent.html`;

const GENDERS: { key: Gender; label: string }[] = [
  { key: "men", label: "Men" },
  { key: "women", label: "Women" },
];

const wholePercent = (chance: number): string => `${Math.round(chance * 100)}%`;
/** From the two rounded ratings shown beside it, so the sum always adds up. */
export const rise = (r: Pick<RecentRise, "before" | "after">): string => `+${Math.round(r.after) - Math.round(r.before)}`;
// \u2060 is an invisible joiner: it keeps "3–1" on one line.
const beat = (score: string | null): string => (score ? ` ${score.replace("-", "\u2060–\u2060")}` : "");

// ---------- Strip on the Ratings page ----------

/** The top item of each list. Each tile opens its part of the page. */
export function recentStrip(data: RecentData): HTMLElement {
  const tile = (part: string, label: string, main: string, detail: string): HTMLElement =>
    el("a", { className: "strip-tile", attrs: { href: `${RECENT_URL}#${part}` } }, [
      el("span", { className: "strip-label", text: label }),
      el("strong", { text: main }),
      el("span", { className: "strip-detail", text: detail }),
    ]);
  const title = data.titles[0];
  const winners = title ? [title.men, title.women].flatMap((t) => (t ? [t.winner.name] : [])) : [];
  const topRise = [...data.men.rises, ...data.women.rises].sort((a, b) => b.rise - a.rise)[0];
  const topUpset = [...data.men.upsets, ...data.women.upsets].sort((a, b) => a.chance - b.chance)[0];
  return el("nav", { className: "recent-strip panel", attrs: { "aria-label": `Last ${data.days} days` } }, [
    el("a", { className: "strip-head", attrs: { href: RECENT_URL } }, [
      el("strong", { text: `Last ${data.days} days` }),
      el("span", { text: "See all ›" }),
    ]),
    title ? tile("titles", "Latest titles", winners.join(", "), title.event) : null,
    topRise
      ? tile(
          "rises",
          "Biggest rise",
          `${topRise.player.name} ${rise(topRise)}`,
          `From ${formatRatingWhole(topRise.before)} to ${formatRatingWhole(topRise.after)}`,
        )
      : null,
    topUpset
      ? tile(
          "upsets",
          "Biggest upset",
          `${topUpset.winner.name} beat ${topUpset.loser.name}`,
          `Had a ${wholePercent(topUpset.chance)} chance to win`,
        )
      : null,
  ]);
}

// ---------- The page ----------

const longDate = new Intl.DateTimeFormat("en-GB", { dateStyle: "long", timeZone: "UTC" });
const shortDate = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeZone: "UTC" });

function hero(data: RecentData): HTMLElement {
  const tile = (label: string, value: number): HTMLElement =>
    el("div", { className: "pl-tile" }, [
      el("strong", { className: "num", text: value.toLocaleString("en-GB") }),
      el("span", { className: "pl-tile-label", text: label }),
    ]);
  const titles = data.titles.reduce((n, t) => n + (t.men ? 1 : 0) + (t.women ? 1 : 0), 0);
  return el("section", { className: "table-hero" }, [
    el("h1", { text: `Last ${data.days} days` }),
    el("p", { className: "lead", text: `${longDate.formatRange(new Date(data.from), new Date(data.to))}.` }),
    el("div", { className: "controls pl-score" }, [
      tile("rated matches", data.matches),
      tile("players", data.players),
      tile(titles === 1 ? "singles title" : "singles titles", titles),
    ]),
  ]);
}

function section(id: string, title: string, parts: (HTMLElement | null)[]): HTMLElement {
  return el("section", { className: "pl-panel panel recent-part", attrs: { id } }, [el("h2", { text: title }), ...parts]);
}

const nameWithFlag = (player: RecentPlayer): HTMLElement =>
  el("span", { className: "pl-name" }, [flag(player), el("span", { text: player.name })]);

function titles(data: RecentData): HTMLElement {
  const winner = (label: string, title: RecentTitle["men"]): HTMLElement =>
    el("div", { className: "title-winner" }, [
      el("span", { className: "title-gender", text: label }),
      title
        ? el("a", { className: "recent-link", attrs: { href: playerUrl(title.winner.player_sk) } }, [
            nameWithFlag(title.winner),
          ])
        : el("span", { text: "–" }),
      title
        ? el("small", {
            text: title.score
              ? `Beat ${title.loser.name}${beat(title.score)}`
              : `${title.loser.name} could not play or finish the final`,
          })
        : null,
    ]);
  const row = (t: RecentTitle): HTMLElement =>
    el("li", {}, [
      el("div", { className: "title-event" }, [
        t.iso
          ? el("img", {
              className: "flag",
              attrs: { src: `https://flagcdn.com/w80/${t.iso}.png`, alt: "", width: "28", height: "21" },
            })
          : el("span"),
        el("b", { text: t.event }),
        el("small", { text: shortDate.formatRange(new Date(t.start), new Date(t.end)) }),
      ]),
      winner("Men", t.men),
      winner("Women", t.women),
    ]);
  return section("titles", "Singles titles", [
    data.titles.length > 0
      ? el("ul", { className: "title-list" }, data.titles.map(row))
      : el("p", { className: "pl-hint", text: "No singles event finished in this period." }),
  ]);
}

/** Men and women side by side. */
function pair<T>(data: RecentData, pick: (list: RecentData[Gender]) => T[], row: (item: T, gender: Gender) => HTMLElement): HTMLElement {
  return el(
    "div",
    { className: "pl-pair" },
    GENDERS.map(({ key, label }) => {
      const items = pick(data[key]);
      return el("div", {}, [
        el("h3", { text: label }),
        items.length > 0
          ? el("ol", { className: "rival-list" }, items.map((item) => el("li", {}, [row(item, key)])))
          : el("p", { className: "pl-hint", text: "None in this period." }),
      ]);
    }),
  );
}

function rises(data: RecentData): HTMLElement {
  return section("rises", "Biggest rises", [
    pair(data, (list) => list.rises, (r, gender) =>
      el("a", { className: "recent-link recent-row", attrs: { href: playerUrl(r.player.player_sk) } }, [
        avatar(r.player, gender, 44),
        el("span", { className: "recent-who" }, [
          nameWithFlag(r.player),
          el("small", {
            text: `From ${formatRatingWhole(r.before)} to ${formatRatingWhole(r.after)}, ${r.matches} matches`,
          }),
        ]),
        el("strong", { className: "num is-rise", text: rise(r) }),
      ]),
    ),
    el("p", {
      className: "pl-hint",
      text: `Players with ${data.min_rise_matches} or more matches in this period, and an RD of ${data.max_rd} or less before it.`,
    }),
  ]);
}

function upsets(data: RecentData): HTMLElement {
  return section("upsets", "Biggest upsets", [
    pair(data, (list) => list.upsets, (u: RecentUpset, gender) =>
      el(
        "a",
        { className: "recent-link recent-row", attrs: { href: h2hUrl(u.winner.player_sk, u.loser.player_sk) } },
        [
          avatar(u.winner, gender, 44),
          el("span", { className: "recent-who" }, [
            nameWithFlag(u.winner),
            el("span", { className: "recent-beat", text: `beat ${u.loser.name}${beat(u.score)}` }),
            el("small", { text: `${formatDate(u.date)}, ${u.event}` }),
          ]),
          el("strong", { className: "num", text: wholePercent(u.chance) }),
        ],
      ),
    ),
    el("p", {
      className: "pl-hint",
      text: `The percentage is the winner's chance before the match. Both players had an RD of ${data.max_rd} or less. Open one to compare the two.`,
    }),
  ]);
}

export function recentPage(data: RecentData): HTMLElement[] {
  return [hero(data), titles(data), rises(data), upsets(data)];
}
