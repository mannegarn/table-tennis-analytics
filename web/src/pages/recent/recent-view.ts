// The last 30 days: singles titles, biggest rating rises and biggest upsets.
//
// All of it comes from recent.json (app/lib/recent.py).

import { beat, factRow, upsetRow } from "@/components/fact-rows";
import type { GenderSwitch } from "@/components/gender-columns";
import { infoHint, infoPanel } from "@/components/info-panel";
import { countryFlag } from "@/components/player-ui";
import { slidingLists } from "@/components/sliding-lists";
import { thinLink } from "@/components/thin-link";
import type { Gender, RecentData, RecentRise, RecentTitle } from "@/data/types";
import { el } from "@/lib/dom";
import { capitalise, formatChance, formatDates, formatLongDates, formatWhole } from "@/lib/format";
import { eventUrl, playerUrl } from "@/lib/links";
import { GENDER_LABEL, GENDERS } from "@/stats/players";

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

/** One title: the event, then the men's and the women's winner. */
function titleRow(title: RecentTitle): HTMLElement {
  const winner = (gender: Gender): HTMLElement => {
    const final = title[gender];
    // Not every event has a final for both.
    if (!final) return el("span", { className: `title-none is-${gender}`, text: "–" });
    const { winner: player, loser, score } = final;
    const note = score ? capitalise(beat(loser.name, score)) : `${loser.name} could not play or finish the final`;
    const row = factRow({ player, gender, notes: [note] }, playerUrl(player.player_sk), `is-${gender}`);
    row.append(el("span", { className: "title-gender", text: GENDER_LABEL[gender] }));
    return row;
  };
  return el("li", {}, [
    el("div", { className: "title-event" }, [
      title.iso ? countryFlag(title.iso, 36) : null,
      el("b", {}, [thinLink(title.event, eventUrl(title.event_sk))]),
      el("small", { text: formatDates(title.start, title.end) }),
    ]),
    ...GENDERS.map(winner),
  ]);
}

function titles(data: RecentData): HTMLElement {
  if (data.titles.length === 0) {
    return infoPanel("Singles titles", [infoHint("No singles event finished in this period.")], { id: "titles" });
  }
  // Only on a wide screen, and each winner says it too, so a screen reader can skip it.
  const headings = el(
    "div",
    { className: "title-headings", attrs: { "aria-hidden": "true" } },
    ["Event", ...GENDERS.map((gender) => GENDER_LABEL[gender])].map((text) => el("h3", { text })),
  );
  return infoPanel(
    "Singles titles",
    [headings, el("ul", { className: "link-list title-list" }, data.titles.map(titleRow))],
    { id: "titles" },
  );
}

function rises(data: RecentData, columns: GenderSwitch): HTMLElement {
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
      slidingLists(columns, (gender) => data[gender].rises, row, "None in this period."),
      infoHint(
        `Players with ${data.min_rise_matches} or more matches in this period, and a sure rating (± of ${data.max_rd} or less) before the first one.`,
      ),
    ],
    { id: "rises" },
  );
}

function upsets(data: RecentData, columns: GenderSwitch): HTMLElement {
  return infoPanel(
    "Biggest upsets",
    [
      slidingLists(
        columns,
        (gender) => data[gender].upsets,
        (upset, gender) => upsetRow(upset, gender, formatChance(upset.chance)),
        "None in this period.",
      ),
      infoHint(
        `The percentage is the win chance the winner had before the match. Only matches where both ratings were sure (± of ${data.max_rd} or less) count. Open a match to compare the two players.`,
      ),
    ],
    { id: "upsets" },
  );
}

/** Both / Men / Women changes the rises and the upsets. A title is of an event, so it has both. */
export function recentPage(data: RecentData, columns: GenderSwitch): HTMLElement[] {
  return [hero(data), titles(data), rises(data, columns), upsets(data, columns)];
}
