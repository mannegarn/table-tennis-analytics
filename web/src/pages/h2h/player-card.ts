// The card of a picked player, above the chart.

import { avatar, detailsLink, flag, styleBadge } from "@/components/player-ui";
import type { PlayerEntry } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatDate, formatDecimal, titleCase } from "@/lib/format";
import { playerUrl } from "@/lib/links";
import { GENDER_LABEL } from "@/stats/players";

/** series 1 or 2 is the player's colour in the chart. */
export function playerCard(player: PlayerEntry, series: number, onRemove: () => void): HTMLElement {
  const remove = el("button", {
    className: "card-remove",
    text: "×",
    attrs: { type: "button", "aria-label": `Remove ${player.name}` },
  });
  remove.addEventListener("click", onRemove);

  const rank = player.defaultRank != null ? ` #${player.defaultRank}` : "";
  const facts = [
    `±${Math.round(player.rd)}`,
    `Peak ${formatDecimal(player.peak_rating)} (${formatDate(player.peak_date)})`,
    `${player.wins} W / ${player.losses} L (${countOf(player.matches, "match", "matches")})`,
  ];
  return el("article", { className: `card series-${series}` }, [
    avatar(player, player.gender, 56),
    el("div", { className: "card-body" }, [
      el("div", { className: "card-name" }, [document.createTextNode(player.name), styleBadge(player)]),
      el("div", { className: "card-meta" }, [
        flag(player),
        el("span", { text: `${titleCase(player.country)} · ${GENDER_LABEL[player.gender]}${rank}` }),
      ]),
      el("div", { className: "card-stats" }, [
        el("span", { className: "num card-rating", text: formatDecimal(player.rating) }),
        ...facts.map((text) => el("span", { text })),
      ]),
    ]),
    detailsLink(player.name, playerUrl(player.player_sk)),
    remove,
  ]);
}
