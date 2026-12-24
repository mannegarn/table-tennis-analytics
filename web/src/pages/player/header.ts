// The purple header of a player's page: photo, name, facts and the six main numbers.

import { heroTile } from "@/components/info-panel";
import { playerStats, traitsText, whereText } from "@/components/player-facts";
import { avatar, flag, styleBadge } from "@/components/player-ui";
import type { LeaderboardData, PlayerEntry } from "@/data/types";
import { el } from "@/lib/dom";
import { h2hUrl, playerUrl } from "@/lib/links";
import { GENDER_LABEL, noRankReason } from "@/stats/players";

export function playerHeader(player: PlayerEntry, data: LeaderboardData): HTMLElement {
  const traits = traitsText(player);
  const rank =
    player.defaultRank != null
      ? { value: `#${player.defaultRank}`, note: `${GENDER_LABEL[player.gender]}, active players` }
      : { value: "None", note: noRankReason(player) };

  return el("section", { className: "table-hero" }, [
    el("div", { className: "pl-id" }, [
      avatar(player, player.gender, 112),
      el("div", { className: "pl-who" }, [
        el("h1", {}, [document.createTextNode(player.name), styleBadge(player)]),
        el("p", { className: "pl-where" }, [flag(player), el("span", { text: whereText(player) })]),
        traits ? el("p", { className: "pl-traits", text: traits }) : null,
        el("p", { className: "pl-links" }, [
          el("a", { text: "Head to head", attrs: { href: h2hUrl(player.player_sk) } }),
          el("a", { text: "Find a player", attrs: { href: playerUrl() } }),
        ]),
      ]),
    ]),
    el("div", { className: "controls hero-tiles" }, playerStats(player, rank, data).map(heroTile)),
  ]);
}
