// The last few matches, on the Overview tab, with a link to all of them.

import { infoPanel } from "@/components/info-panel";
import type { Panel } from "@/components/page-tabs";
import { thinLink } from "@/components/thin-link";
import type { HistoryPoint, PlayerEntry, Players } from "@/data/types";
import { el } from "@/lib/dom";
import { matchRow, matchTable } from "./match-row";
import { MIN_FOR_TABS } from "./player-tabs";

const SHOWN = 5;

export function lastMatches(
  players: Players,
  player: PlayerEntry,
  points: HistoryPoint[],
  openMatches: () => void,
): Panel {
  if (player.matches < MIN_FOR_TABS) return null; // They are all on the same page.
  if (points.length === 0) return null;
  return () => {
    const last = points.slice(-SHOWN).reverse(); // The history is oldest first.
    const { table } = matchTable(last.map((point) => matchRow(players, player, point)));
    const url = new URL(location.href);
    url.searchParams.set("tab", "matches");
    const all = thinLink(`All ${points.length} matches`, url.href);
    all.addEventListener("click", (event) => {
      if (event.ctrlKey || event.metaKey || event.shiftKey) return; // A new tab or window of the browser.
      event.preventDefault();
      openMatches();
    });
    return infoPanel(`Last ${SHOWN} matches`, [table, el("p", { className: "pl-all" }, [all])]);
  };
}
