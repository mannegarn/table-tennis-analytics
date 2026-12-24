// The Players tab with no player chosen: a search box and the top rated players.

import { infoPair, infoPanel } from "@/components/info-panel";
import { avatar, nameWithFlag } from "@/components/player-ui";
import { createPlayerSearch } from "@/components/search";
import type { Gender, PlayerEntry } from "@/data/types";
import { el } from "@/lib/dom";
import { formatWhole } from "@/lib/format";
import { playerUrl } from "@/lib/links";
import { GENDERS } from "@/stats/players";

/** Players per list. */
const TOP_PLAYERS = 10;

function topPlayers(entries: PlayerEntry[], gender: Gender): HTMLElement {
  const top = entries.filter((p) => p.gender === gender && p.defaultRank != null).slice(0, TOP_PLAYERS);
  return el("div", {}, [
    el("h3", { text: `Top ${gender}` }),
    el(
      "ol",
      { className: "link-list" },
      top.map((p) =>
        el("li", {}, [
          el("a", { className: "top-player", attrs: { href: playerUrl(p.player_sk) } }, [
            el("span", { className: "num", text: String(p.defaultRank) }),
            avatar(p, p.gender, 36),
            nameWithFlag(p.name, p),
            el("strong", { className: "num", text: formatWhole(p.rating) }),
          ]),
        ]),
      ),
    ),
  ]);
}

/** unknown: the address has a player who is not listed. */
export function searchPage(entries: PlayerEntry[], unknown: boolean): HTMLElement[] {
  const search = createPlayerSearch(entries, (player) => location.assign(playerUrl(player.player_sk)));
  return [
    el("section", { className: "table-hero" }, [
      el("h1", { text: "Players" }),
      el("p", {
        className: "lead",
        text: unknown
          ? "That player is not on the list. Search for another one."
          : "Search for a player to see their matches.",
      }),
      search.element,
    ]),
    infoPanel("Top rated players", [infoPair(GENDERS.map((gender) => topPlayers(entries, gender)))]),
  ];
}
