// The Players tab with no player chosen: a search box and the top rated men and women.

import { avatar, nameWithFlag } from "@/components/player-ui";
import { type RankedList, rankedLists } from "@/components/ranked-lists";
import { createPlayerSearch } from "@/components/search";
import type { Gender, PlayerEntry } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatPercent, formatWhole } from "@/lib/format";
import { playerUrl } from "@/lib/links";

/** Players per list. */
const TOP_PLAYERS = 10;

function topPlayers(entries: PlayerEntry[], gender: Gender): RankedList {
  // entries is in rating order, so these are number 1, 2, 3 and so on.
  const ranked = entries.filter((p) => p.gender === gender && p.defaultRank != null);
  const top = ranked.slice(0, TOP_PLAYERS);
  return {
    count: `Top ${top.length} of ${formatWhole(ranked.length)} active players`,
    order: "highest rated first",
    items: top.map((p) => ({
      picture: avatar(p, gender, 44),
      name: nameWithFlag(p.name, p),
      href: playerUrl(p.player_sk),
      line: `${formatPercent(p.win_pct)} won, ${countOf(p.matches, "match", "matches")}`,
      value: formatWhole(p.rating),
    })),
  };
}

/** unknown: the address has a player who is not listed. */
export function searchPage(entries: PlayerEntry[], unknown: boolean, bar: HTMLElement): HTMLElement[] {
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
    rankedLists(bar, (gender) => topPlayers(entries, gender)).element,
  ];
}
