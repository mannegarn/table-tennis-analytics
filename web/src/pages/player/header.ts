// The purple header of a player's page: photo, name, facts and the six main numbers.

import { playerStats, traitsText, whereText } from "@/components/player-facts";
import { avatar, flag, styleBadge } from "@/components/player-ui";
import type { PlayerEntry } from "@/data/types";
import { el } from "@/lib/dom";
import { h2hUrl, playerUrl } from "@/lib/links";
import { DEFAULT_MIN_MATCHES, GENDER_LABEL } from "@/stats/players";

export function playerHeader(player: PlayerEntry, trendDays: number): HTMLElement {
  const traits = traitsText(player);
  const rank =
    player.defaultRank != null
      ? { value: `#${player.defaultRank}`, note: `${GENDER_LABEL[player.gender]}, active players` }
      : { value: "None", note: `Inactive or under ${DEFAULT_MIN_MATCHES} matches` };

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
    el(
      "div",
      { className: "controls hero-tiles" },
      playerStats(player, rank, trendDays).map(({ label, value, note }) =>
        el("div", { className: "hero-tile" }, [
          el("span", { className: "hero-tile-label", text: label }),
          el("strong", { className: "num", text: value }),
          el("span", { className: "hero-tile-note", text: note }),
        ]),
      ),
    ),
  ]);
}
