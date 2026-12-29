// The card of a picked player, on their side of the header.

import { avatar, flag, styleBadge } from "@/components/player-ui";
import { thinLink } from "@/components/thin-link";
import type { PlayerEntry } from "@/data/types";
import { el } from "@/lib/dom";
import { formatDate, formatWhole, titleCase } from "@/lib/format";
import { playerUrl } from "@/lib/links";
import { GENDER_LABEL, recordText } from "@/stats/players";

/** series 1 or 2 is the player's colour in the chart. */
export function playerCard(
  player: PlayerEntry,
  series: number,
  onChange: () => void,
  onRemove: () => void,
): HTMLElement {
  const button = (className: string, text: string, label: string, onClick: () => void): HTMLElement => {
    const node = el("button", { className, text, attrs: { type: "button", "aria-label": label } });
    node.addEventListener("click", onClick);
    return node;
  };

  const rank = player.defaultRank != null ? ` #${player.defaultRank}` : "";
  const facts = [
    `±${Math.round(player.rd)}`,
    `Peak ${formatWhole(player.peak_rating)} (${formatDate(player.peak_date)})`,
    recordText(player),
  ];
  return el("article", { className: `card series-${series}` }, [
    avatar(player, player.gender, 64),
    el("div", { className: "card-body" }, [
      el("div", { className: "card-name" }, [thinLink(player.name, playerUrl(player.player_sk))]),
      el("div", { className: "card-meta" }, [
        flag(player),
        styleBadge(player),
        el("span", { text: `${titleCase(player.country)} · ${GENDER_LABEL[player.gender]}${rank}` }),
      ]),
      el("div", { className: "card-stats" }, [
        el("span", { className: "num card-rating", text: formatWhole(player.rating) }),
        ...facts.map((text) => el("span", { text })),
      ]),
    ]),
    button("card-change", "Change", `Change ${player.name}`, onChange),
    button("card-remove", "×", `Remove ${player.name}`, onRemove),
  ]);
}
