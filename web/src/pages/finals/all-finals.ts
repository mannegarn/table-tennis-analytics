// The finals of everyone, a tab each: who won the most, and the newest ones.

import { beat, factLines, factRow } from "@/components/fact-rows";
import { genderSwitch } from "@/components/gender-columns";
import { listTabs, type PageList } from "@/components/list-tabs";
import type { FinalsData } from "@/data/types";
import { el } from "@/lib/dom";
import { countOf, formatDate, formatMonth, formatPercent, formatWhole } from "@/lib/format";
import { finalsUrl, h2hUrl } from "@/lib/links";
import { mostWon } from "./tally";

const NOT_COUNTED = "Singles matches inside a team final do not count, nor do walkovers and unfinished finals.";

const winners = (data: FinalsData): PageList =>
  factLines({
    id: "most-won",
    tab: "Most won",
    intro: "Who won the most singles finals.",
    plainIntro: true,
    of: ["player", "players"],
    order: "most finals won first",
    hints: [`Open a player to see their finals. ${NOT_COUNTED}`],
    pick: (gender) => mostWon(data.finals.filter((final) => final.gender === gender)),
    row({ player_sk, won, played }, gender, place) {
      const player = data.players[player_sk];
      if (!player) return el("span"); // The export has everyone in a final.
      const notes = [`${countOf(played, "final", "finals")}, ${formatPercent((100 * won) / played)} won`];
      return factRow({ player, gender, place, value: formatWhole(won), notes }, finalsUrl(player_sk));
    },
  });

const newest = (data: FinalsData): PageList =>
  factLines({
    id: "newest",
    tab: "Newest",
    intro: "Every singles final, with its winner.",
    plainIntro: true,
    of: ["final", "finals"],
    order: "newest first",
    places: false,
    hints: [`Open a final to compare the two players. ${NOT_COUNTED}`],
    pick: (gender) => data.finals.filter((final) => final.gender === gender),
    row({ winner, loser, score, event, date }, gender) {
      const player = data.players[winner];
      if (!player) return el("span");
      const line = beat(data.players[loser]?.name ?? "", score);
      return factRow(
        { player, gender, medal: "gold", line, notes: [`${formatDate(date)}, ${event}`] },
        h2hUrl(winner, loser),
      );
    },
  });

/** unknown: the address has a player without a final. */
export function allFinals(data: FinalsData, unknown: boolean): HTMLElement[] {
  const lead = `${countOf(data.finals.length, "singles final", "singles finals")} since ${formatMonth(data.from)}.`;
  return [
    el("section", { className: "page-head" }, [
      el("h1", { text: "Finals" }),
      el("p", { className: "lead", text: unknown ? `That player has no singles final. Here are all ${lead}` : lead }),
    ]),
    listTabs(genderSwitch(), [winners(data), newest(data)]).element,
  ];
}
